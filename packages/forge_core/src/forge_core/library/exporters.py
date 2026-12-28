"""PBR materials and skies ready for the engines: Unreal (Python script for the editor), Unity (editor script) and Godot (.tres)."""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import Field

from ..i18n import tr
from ..pipeline import ExportContext, Exporter, ExportParams

if TYPE_CHECKING:
    from ..assets import AssetVersion

MAPS = ("albedo", "normal", "roughness", "ao", "metallic", "height", "opacity")


class EngineParams(ExportParams):
    engine: Literal["unreal", "unity", "godot"] = Field("unreal", description="engine that will receive it")


def _name(slug: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", slug).strip("_") or "Asset"


def _fill(template: str, **values: str) -> str:
    for k, v in values.items():
        template = template.replace(f"@{k}@", v)
    return template


def _zip(ctx: ExportContext, engine: str, name: str, files: dict[str, Path | str]) -> list[Path]:
    dest = ctx.out_dir / f"{ctx.asset.slug}-{engine}.zip"
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for arc, x in files.items():
            if isinstance(x, Path):
                z.write(x, f"{name}/{arc}")
            else:
                z.writestr(f"{name}/{arc}", x)
    return [dest]


UE_HEAD = '''# In Unreal: Tools > Execute Python Script... and choose this file (needs the "Python Editor Script Plugin").
import os
import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
DEST = "/Game/AssetForge/@name@"
tools = unreal.AssetToolsHelpers.get_asset_tools()


def bring(filename, asset_name):
    task = unreal.AssetImportTask()
    task.filename = os.path.join(HERE, filename)
    task.destination_path = DEST
    task.destination_name = asset_name
    task.automated = task.replace_existing = task.save = True
    tools.import_asset_tasks([task])
    return unreal.load_asset(DEST + "/" + asset_name)


'''
UE_MATERIAL = UE_HEAD + '''MAPS = @maps@
lib = unreal.MaterialEditingLibrary
P = unreal.MaterialProperty
S = unreal.MaterialSamplerType
SLOTS = {"albedo": (P.MP_BASE_COLOR, S.SAMPLERTYPE_COLOR), "normal": (P.MP_NORMAL, S.SAMPLERTYPE_NORMAL),
         "roughness": (P.MP_ROUGHNESS, S.SAMPLERTYPE_MASKS), "ao": (P.MP_AMBIENT_OCCLUSION, S.SAMPLERTYPE_MASKS),
         "metallic": (P.MP_METALLIC, S.SAMPLERTYPE_MASKS), "opacity": (P.MP_OPACITY_MASK, S.SAMPLERTYPE_MASKS)}
path = DEST + "/M_@name@"
if unreal.EditorAssetLibrary.does_asset_exist(path):
    unreal.EditorAssetLibrary.delete_asset(path)
mat = tools.create_asset("M_@name@", DEST, unreal.Material, unreal.MaterialFactoryNew())
if "opacity" in MAPS:
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
uv = lib.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -900, 0)
tiling = lib.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -900, 120)
tiling.set_editor_property("parameter_name", "Tiling")
tiling.set_editor_property("default_value", 1.0)
scaled = lib.create_material_expression(mat, unreal.MaterialExpressionMultiply, -720, 0)
lib.connect_material_expressions(uv, "", scaled, "A")
lib.connect_material_expressions(tiling, "", scaled, "B")
for i, key in enumerate(MAPS):
    tex = bring(key + ".png", "T_@name@_" + key)
    if key == "normal":
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        tex.set_editor_property("srgb", False)
        tex.set_editor_property("flip_green_channel", True)  # the file is OpenGL (Y+), Unreal uses DirectX (Y-)
    elif key != "albedo":
        tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_MASKS)
        tex.set_editor_property("srgb", False)
    unreal.EditorAssetLibrary.save_loaded_asset(tex)
    if key not in SLOTS:
        continue
    slot, sampler = SLOTS[key]
    node = lib.create_material_expression(mat, unreal.MaterialExpressionTextureSampleParameter2D, -480, i * 260)
    node.set_editor_property("parameter_name", key.capitalize())
    node.set_editor_property("texture", tex)
    node.set_editor_property("sampler_type", sampler)
    lib.connect_material_expressions(scaled, "", node, "UVs")
    lib.connect_material_property(node, "RGB" if key in ("albedo", "normal") else "R", slot)
lib.recompile_material(mat)
unreal.EditorAssetLibrary.save_loaded_asset(mat)
unreal.log("Asset Forge: " + path + " ready")
'''
UE_SKY = UE_HEAD + '''cube = bring("sky.hdr", "HDR_@name@")
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
# with the "HDRI Backdrop" plugin on, the sky is also visible; without it, only the light comes from the HDRI
backdrop = None
if unreal.EditorAssetLibrary.does_asset_exist("/HDRIBackdrop/Blueprints/HDRIBackdrop"):
    backdrop = unreal.load_object(None, "/HDRIBackdrop/Blueprints/HDRIBackdrop.HDRIBackdrop_C")
if backdrop:
    actor = actors.spawn_actor_from_class(backdrop, unreal.Vector(0, 0, 0))
    actor.set_editor_property("Cubemap", cube)
else:
    actor = actors.spawn_actor_from_class(unreal.SkyLight, unreal.Vector(0, 0, 0))
    light = actor.get_component_by_class(unreal.SkyLightComponent)
    light.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    light.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
    light.set_editor_property("cubemap", cube)
actor.set_actor_label("@name@ sky")
unreal.log("Asset Forge: sky ready")
'''

UNITY_HEAD = '''using System.IO;
using UnityEditor;
using UnityEngine;

public static class AssetForge_@name@
{
    static string Folder()
    {
        var guid = AssetDatabase.FindAssets("AssetForge_@name@ t:MonoScript")[0];
        return Path.GetDirectoryName(Path.GetDirectoryName(AssetDatabase.GUIDToAssetPath(guid))).Replace('\\\\', '/');
    }

'''
UNITY_MATERIAL = "// Creates the material next to the textures. Menu: Assets > Asset Forge > Create material @name@\n" + UNITY_HEAD + '''    static Texture2D Load(string file, bool normal, bool srgb)
    {
        var path = Folder() + "/" + file + ".png";
        var importer = AssetImporter.GetAtPath(path) as TextureImporter;
        if (importer == null) return null;
        importer.textureType = normal ? TextureImporterType.NormalMap : TextureImporterType.Default;
        importer.sRGBTexture = srgb;
        importer.SaveAndReimport();
        return AssetDatabase.LoadAssetAtPath<Texture2D>(path);
    }

    [MenuItem("Assets/Asset Forge/Create material @name@")]
    public static void Create()
    {
        var shader = Shader.Find("Universal Render Pipeline/Lit");
        if (shader == null) shader = Shader.Find("Standard");
        var mat = new Material(shader);
        var albedo = Load("albedo", false, true);
        if (mat.HasProperty("_BaseMap")) mat.SetTexture("_BaseMap", albedo);
        if (mat.HasProperty("_MainTex")) mat.SetTexture("_MainTex", albedo);
        var normal = Load("normal", true, false);
        if (normal != null) { mat.SetTexture("_BumpMap", normal); mat.EnableKeyword("_NORMALMAP"); }
        var mask = Load("metallic_smoothness", false, false);
        if (mask != null)
        {
            mat.SetTexture("_MetallicGlossMap", mask);
            mat.EnableKeyword("_METALLICSPECGLOSSMAP");
            mat.EnableKeyword("_METALLICGLOSSMAP");
            if (mat.HasProperty("_Smoothness")) mat.SetFloat("_Smoothness", 1f);
            if (mat.HasProperty("_GlossMapScale")) mat.SetFloat("_GlossMapScale", 1f);
        }
        var ao = Load("ao", false, false);
        if (ao != null) { mat.SetTexture("_OcclusionMap", ao); mat.EnableKeyword("_OCCLUSIONMAP"); }
        AssetDatabase.CreateAsset(mat, AssetDatabase.GenerateUniqueAssetPath(Folder() + "/@name@.mat"));
        AssetDatabase.SaveAssets();
        Selection.activeObject = mat;
    }
}
'''
UNITY_SKY = "// Uses the HDRI as the sky of the open scene. Menu: Assets > Asset Forge > Use sky @name@\n" + UNITY_HEAD + '''    [MenuItem("Assets/Asset Forge/Use sky @name@")]
    public static void Create()
    {
        var mat = new Material(Shader.Find("Skybox/Panoramic"));
        mat.SetTexture("_MainTex", AssetDatabase.LoadAssetAtPath<Texture>(Folder() + "/@file@"));
        AssetDatabase.CreateAsset(mat, AssetDatabase.GenerateUniqueAssetPath(Folder() + "/@name@.mat"));
        RenderSettings.skybox = mat;
        DynamicGI.UpdateEnvironment();
    }
}
'''


def _godot_material(name: str, maps: list[str]) -> str:
    slots = {"albedo": "albedo_texture", "normal": "normal_texture", "roughness": "roughness_texture", "ao": "ao_texture",
             "metallic": "metallic_texture"}
    used = [m for m in maps if m in slots]
    out = [f'[gd_resource type="StandardMaterial3D" load_steps={len(used) + 1} format=3]', ""]
    out += [f'[ext_resource type="Texture2D" path="res://{name}/{m}.png" id="{m}"]' for m in used] + ["", "[resource]"]
    out += [f'{slots[m]} = ExtResource("{m}")' for m in used]
    out += [line for m, line in (("normal", "normal_enabled = true"), ("ao", "ao_enabled = true"), ("metallic", "metallic = 1.0")) if m in used]
    return "\n".join(out) + "\n"


def _godot_sky(name: str, file: str) -> str:
    return f'''[gd_resource type="Environment" load_steps=4 format=3]

[ext_resource type="Texture2D" path="res://{name}/{file}" id="sky"]

[sub_resource type="PanoramaSkyMaterial" id="mat"]
panorama = ExtResource("sky")

[sub_resource type="Sky" id="sky_res"]
sky_material = SubResource("mat")

[resource]
background_mode = 2
sky = SubResource("sky_res")
ambient_light_source = 3
reflected_light_source = 2
tonemap_mode = 3
'''


class MaterialExporter(Exporter):
    id = "library.material"
    title = "Material for the engine (Unreal, Unity, Godot)"
    description = ("Zip with the PBR textures and what creates the material: a Python script for Unreal, an editor script for Unity "
                   "(URP or built-in) or a .tres for Godot.")
    kinds = {"image"}
    any_modality = True
    Params = EngineParams

    def accepts(self, asset: "AssetVersion") -> bool:
        names = {f.path for f in asset.files}
        return super().accepts(asset) and {"albedo.png", "normal.png"} <= names

    def run(self, ctx: ExportContext, params: EngineParams) -> list[Path]:
        name = _name(ctx.asset.slug)
        maps = [m for m in MAPS if (ctx.version_dir / f"{m}.png").is_file()]
        files: dict[str, Path | str] = {f"{m}.png": ctx.version_dir / f"{m}.png" for m in maps}
        if params.engine == "unreal":
            files["import_unreal.py"] = _fill(UE_MATERIAL, name=name, maps=json.dumps(maps))
        elif params.engine == "unity":
            if "roughness" in maps:
                files["metallic_smoothness.png"] = _metallic_smoothness(ctx)
            files[f"Editor/AssetForge_{name}.cs"] = _fill(UNITY_MATERIAL, name=name)
        else:
            files[f"{name}.tres"] = _godot_material(name, maps)
        return _zip(ctx, params.engine, name, files)


def _metallic_smoothness(ctx: ExportContext) -> Path:
    """Unity keeps metal in red and smoothness (the opposite of roughness) in alpha."""
    from PIL import Image, ImageOps

    smooth = ImageOps.invert(Image.open(ctx.version_dir / "roughness.png").convert("L"))
    metal = ctx.version_dir / "metallic.png"
    m = Image.open(metal).convert("L").resize(smooth.size) if metal.is_file() else Image.new("L", smooth.size, 0)
    dest = ctx.out_dir / "metallic_smoothness.png"
    Image.merge("RGBA", (m, m, m, smooth)).save(dest)
    return dest


class SkyExporter(Exporter):
    id = "library.hdri"
    title = "Sky for the engine (Unreal, Unity, Godot)"
    description = ("Zip with the HDRI and what puts it in the scene: a Python script for Unreal (sky light, and the HDRI Backdrop when "
                   "its plugin is on), an editor script for Unity or an Environment .tres for Godot. Unreal needs a .hdr file.")
    kinds = {"hdri"}
    any_modality = True
    Params = EngineParams

    def run(self, ctx: ExportContext, params: EngineParams) -> list[Path]:
        name = _name(ctx.asset.slug)
        src = ctx.files("primary")[0]
        files: dict[str, Path | str] = {src.name: src}
        if params.engine == "unreal":
            if src.suffix.lower() != ".hdr":
                raise ValueError(tr("Unreal only takes skies in .hdr, and this one is {ext}: choose one from Poly Haven", ext=src.suffix))
            files["import_unreal.py"] = _fill(UE_SKY, name=name)
        elif params.engine == "unity":
            files[f"Editor/AssetForge_{name}.cs"] = _fill(UNITY_SKY, name=name, file=src.name)
        else:
            files[f"{name}.tres"] = _godot_sky(name, src.name)
        return _zip(ctx, params.engine, name, files)


EXPORTERS = [MaterialExporter(), SkyExporter()]
