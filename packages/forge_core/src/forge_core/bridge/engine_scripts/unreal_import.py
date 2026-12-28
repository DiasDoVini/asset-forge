"""Runs INSIDE Unreal Editor (headless commandlet or an open editor): imports what the bridge staged.

`main(job_path)` reads job.json, writes result.json next to it. Everything is created under job["root"]
(/Game/AssetForge/<project>), every asset gets an "AssetForge" metadata tag and a line in
Content/AssetForge/asset-forge.json. An asset that exists without our tag is never written.

Re-sending updates meshes, textures, animations and sounds in place; material instances, blend spaces and Blueprints
are created once and then belong to the user.
"""
import json
import os
import re
import traceback

import unreal

TAG = "AssetForge"
SHARED = "/Game/AssetForge/_Shared"
MASTER_VERSION = "1"
eal = unreal.EditorAssetLibrary
mel = unreal.MaterialEditingLibrary
tools = unreal.AssetToolsHelpers.get_asset_tools()


class Refused(Exception):
    """The destination belongs to the user."""


def subsystem(name, module):
    """Editor subsystem; without a window its module may not be loaded yet."""
    cls = getattr(unreal, name)
    found = unreal.get_editor_subsystem(cls)
    if found is None:
        unreal.load_module(module)
        found = unreal.get_editor_subsystem(cls)
    if found is None:
        raise RuntimeError("{} is not available in this editor".format(name))
    return found


class Session:
    def __init__(self, job):
        self.job = job
        self.log = []
        self.item = None          # report row of the item being imported (None = shared assets)
        self.touched = []         # asset paths to save

    def note(self, text):
        self.log.append(text)
        unreal.log("Asset Forge: " + text)

    def warn(self, text):
        self.log.append("warning: " + text)
        if self.item is not None:
            self.item.setdefault("warnings", []).append(text)
        unreal.log_warning("Asset Forge: " + text)

    # ---- ownership ----
    def mine(self, path):
        """True when the asset may be written: it does not exist or carries our tag."""
        if not eal.does_asset_exist(path):
            return True
        a = eal.load_asset(path)
        return bool(a and eal.get_metadata_tag(a, TAG))

    def finished(self, path):
        """The first import of this asset went all the way: from then on its settings belong to the user."""
        return eal.does_asset_exist(path) and eal.get_metadata_tag(eal.load_asset(path), TAG + "Ready") == "1"

    def claim(self, path):
        if not self.mine(path):
            raise Refused("{} already exists and was not created by Asset Forge".format(path))
        return path

    def own(self, asset, role):
        ref = "shared" if self.item is None else "{}/{}".format(self.job["project"], self.item["ref"])
        eal.set_metadata_tag(asset, TAG, ref)
        path = asset.get_path_name().split(".")[0]
        if path not in self.touched:
            self.touched.append(path)
        if self.item is not None and not any(o["path"] == path for o in self.item["assets"]):
            self.item["assets"].append({"path": path, "class": asset.get_class().get_name(), "role": role})
        return asset

    def shared(self, fn, *args):
        """Runs fn with the assets it makes marked as shared, not as part of the current item."""
        keep, self.item = self.item, None
        try:
            return fn(*args)
        finally:
            self.item = keep

    def save(self):
        for path in self.touched:
            if not eal.save_asset(path, only_if_is_dirty=False):
                self.warn("could not save {}".format(path))
        self.touched = []


def camel(text):
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^A-Za-z0-9]+", text) if p) or "Asset"


def enum(cls, *names):
    for n in names:
        if hasattr(cls, n):
            return getattr(cls, n)
    raise AttributeError("{} has none of {}".format(cls, names))


def try_set(obj, **values):
    """Sets editor properties, ignoring the ones this engine version does not have."""
    for k, v in values.items():
        try:
            obj.set_editor_property(k, v)
        except Exception as e:
            unreal.log("Asset Forge: {} not set ({})".format(k, e))


# ---------------------------------------------------------------- importing files

def import_file(s, src, folder, name):
    """Classic import task, used for textures and sounds."""
    path = s.claim(folder + "/" + name)
    t = unreal.AssetImportTask()
    t.filename = src
    t.destination_path = folder
    t.destination_name = name
    t.automated = True
    t.replace_existing = True
    t.replace_existing_settings = False
    t.save = False
    tools.import_asset_tasks([t])
    asset = eal.load_asset(path)
    if asset is None:
        raise RuntimeError("Unreal could not import {}".format(os.path.basename(src)))
    return asset


def interchange(src, folder, setup):
    """Imports a glTF with the generic Interchange pipeline (materials and textures are handled by us)."""
    pipe = unreal.InterchangeGenericAssetsPipeline()
    mat = pipe.get_editor_property("material_pipeline")
    try_set(mat, import_materials=False)
    try_set(mat.get_editor_property("texture_pipeline"), import_textures=False)
    setup(pipe)
    params = unreal.ImportAssetParameters()
    params.is_automated = True
    params.replace_existing = True
    params.override_pipelines = [unreal.SoftObjectPath(pipe.get_path_name())]
    manager = unreal.InterchangeManager.get_interchange_manager_scripted()
    res = manager.import_asset(folder, unreal.InterchangeManager.create_source_data(src), params)
    objs = list(res) if isinstance(res, (list, unreal.Array)) else []
    if not objs and res:            # older engines return a bool
        objs = [eal.load_asset(a) for a in eal.list_assets(folder, recursive=False)]
    objs = [o for o in objs if o]
    if not objs:
        raise RuntimeError("Unreal could not import {}".format(os.path.basename(src)))
    return objs


# ---------------------------------------------------------------- textures and materials

def texture(s, spec, folder, name):
    tex = import_file(s, spec["file"], folder, name)
    use = spec["use"]
    C, G = unreal.TextureCompressionSettings, unreal.TextureGroup
    if use == "normal":
        try_set(tex, compression_settings=C.TC_NORMALMAP, srgb=False, flip_green_channel=bool(spec.get("opengl", True)),
                lod_group=G.TEXTUREGROUP_WORLD_NORMAL_MAP)
    elif use == "data":
        try_set(tex, compression_settings=C.TC_MASKS, srgb=False)
    elif use == "height":
        try_set(tex, compression_settings=C.TC_GRAYSCALE, srgb=False)
    elif use == "sprite":
        pixel = bool(spec.get("pixel"))
        try_set(tex, compression_settings=C.TC_EDITOR_ICON, srgb=True, never_stream=True,
                mip_gen_settings=unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS,
                lod_group=G.TEXTUREGROUP_PIXELS2D if pixel else G.TEXTUREGROUP_UI)
        if pixel:
            try_set(tex, filter=unreal.TextureFilter.TF_NEAREST)
    else:
        try_set(tex, srgb=True)
    return s.own(tex, "texture")


def _expr(mat, cls, x, y, **props):
    e = mel.create_material_expression(mat, cls, x, y)
    for k, v in props.items():
        e.set_editor_property(k, v)
    return e


def _mul(mat, a, ao, b, bo, x, y):
    m = _expr(mat, unreal.MaterialExpressionMultiply, x, y)
    mel.connect_material_expressions(a, ao, m, "A")
    mel.connect_material_expressions(b, bo, m, "B")
    return m


def _new_master(s, name):
    """(material, needs building). A shared master must carry the usage flags of everything it may end up on: without
    them, instanced, skinned, Nanite or particle uses fall back to the grey default material in a packaged game."""
    path = SHARED + "/" + name
    if eal.does_asset_exist(path):
        m = eal.load_asset(path)
        if eal.get_metadata_tag(m, TAG + "Version") == MASTER_VERSION:
            return m, False
        s.claim(path)
        mel.delete_all_material_expressions(m)
    else:
        m = tools.create_asset(name, SHARED, unreal.Material, unreal.MaterialFactoryNew())
    for use in ("MATUSAGE_SKELETAL_MESH", "MATUSAGE_INSTANCED_STATIC_MESHES", "MATUSAGE_NANITE", "MATUSAGE_MORPH_TARGETS",
                "MATUSAGE_NIAGARA_SPRITES", "MATUSAGE_NIAGARA_MESH_PARTICLES", "MATUSAGE_STATIC_LIGHTING"):
        if hasattr(unreal.MaterialUsage, use):
            mel.set_material_usage(m, getattr(unreal.MaterialUsage, use))
        else:
            s.note("this engine has no {}".format(use))
    return m, True


def _finish_master(s, m):
    mel.recompile_material(m)
    eal.set_metadata_tag(m, TAG + "Version", MASTER_VERSION)
    return s.shared(s.own, m, "material")


def _default_texture(s, key):
    """Neutral maps the master samples when an asset has none (white, flat normal)."""
    name = {"white": "T_AF_White", "data": "T_AF_WhiteData", "normal": "T_AF_FlatNormal"}[key]
    path = SHARED + "/" + name
    if eal.does_asset_exist(path):
        return eal.load_asset(path)
    use = "color" if key == "white" else key
    return s.shared(texture, s, {"file": s.job["defaults"][key], "use": use, "opengl": False}, SHARED, name)


def surface_master(s):
    m, new = _new_master(s, "M_AF_Surface")
    if not new:
        return m
    T = unreal.MaterialSamplerType
    P = unreal.MaterialProperty
    uv = _expr(m, unreal.MaterialExpressionTextureCoordinate, -1500, 0)
    tiling = _expr(m, unreal.MaterialExpressionScalarParameter, -1500, 150, parameter_name="Tiling", default_value=1.0)
    coords = _mul(m, uv, "", tiling, "", -1300, 0)

    def tex(param, default, sampler, y):
        e = _expr(m, unreal.MaterialExpressionTextureSampleParameter2D, -1050, y, parameter_name=param,
                  texture=_default_texture(s, default), sampler_type=sampler)
        mel.connect_material_expressions(coords, "", e, "UVs")
        return e

    base = tex("BaseColorMap", "white", T.SAMPLERTYPE_COLOR, -500)
    tint = _expr(m, unreal.MaterialExpressionVectorParameter, -1050, -250, parameter_name="BaseColorTint",
                 default_value=unreal.LinearColor(1, 1, 1, 1))
    vcol = _expr(m, unreal.MaterialExpressionVertexColor, -1050, -750)
    one = _expr(m, unreal.MaterialExpressionConstant3Vector, -1050, -900, constant=unreal.LinearColor(1, 1, 1, 1))
    amount = _expr(m, unreal.MaterialExpressionScalarParameter, -1050, -1000, parameter_name="VertexColorAmount", default_value=0.0)
    lerp = _expr(m, unreal.MaterialExpressionLinearInterpolate, -800, -800)
    mel.connect_material_expressions(one, "", lerp, "A")
    mel.connect_material_expressions(vcol, "", lerp, "B")
    mel.connect_material_expressions(amount, "", lerp, "Alpha")
    col = _mul(m, _mul(m, base, "RGB", tint, "", -700, -450), "", lerp, "", -500, -450)
    mel.connect_material_property(col, "", P.MP_BASE_COLOR)
    alpha = _mul(m, base, "A", tint, "A", -700, -250)
    mel.connect_material_property(alpha, "", P.MP_OPACITY)
    mel.connect_material_property(alpha, "", P.MP_OPACITY_MASK)

    orm = tex("ORMMap", "data", T.SAMPLERTYPE_MASKS, 50)
    mel.connect_material_property(orm, "R", P.MP_AMBIENT_OCCLUSION)
    for param, out, prop, default, y in (("Roughness", "G", P.MP_ROUGHNESS, 0.8, 100), ("Metallic", "B", P.MP_METALLIC, 0.0, 250)):
        k = _expr(m, unreal.MaterialExpressionScalarParameter, -900, y + 80, parameter_name=param, default_value=default)
        mel.connect_material_property(_mul(m, orm, out, k, "", -650, y), "", prop)
    normal = tex("NormalMap", "normal", T.SAMPLERTYPE_NORMAL, 450)
    mel.connect_material_property(normal, "RGB", P.MP_NORMAL)
    emissive = tex("EmissiveMap", "white", T.SAMPLERTYPE_COLOR, 750)
    glow = _expr(m, unreal.MaterialExpressionVectorParameter, -1050, 1000, parameter_name="EmissiveTint",
                 default_value=unreal.LinearColor(0, 0, 0, 1))
    mel.connect_material_property(_mul(m, emissive, "RGB", glow, "", -700, 800), "", P.MP_EMISSIVE_COLOR)
    return _finish_master(s, m)


FLIPBOOK_HLSL = """float n = max(Rows * Columns, 1.0);
float f = floor(fmod(Time * FramesPerSecond, n));
float2 cell = float2(fmod(f, Columns), floor(f / Columns));
return (UV + cell) / float2(Columns, Rows);"""


def flipbook_master(s):
    """Unlit sprite sheet player for effects: Rows, Columns, FramesPerSecond, Glow; the instance picks the blend mode."""
    m, new = _new_master(s, "M_AF_Flipbook")
    if not new:
        return m
    P = unreal.MaterialProperty
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    m.set_editor_property("two_sided", True)
    scal = {n: _expr(m, unreal.MaterialExpressionScalarParameter, -1300, y, parameter_name=n, default_value=d)
            for n, d, y in (("Rows", 1.0, 0), ("Columns", 1.0, 100), ("FramesPerSecond", 12.0, 200), ("Glow", 1.0, 400))}
    inputs = {"UV": _expr(m, unreal.MaterialExpressionTextureCoordinate, -1300, -200), "Time": _expr(m, unreal.MaterialExpressionTime, -1300, -100),
              "Rows": scal["Rows"], "Columns": scal["Columns"], "FramesPerSecond": scal["FramesPerSecond"]}
    rows = []
    for n in inputs:
        c = unreal.CustomInput()
        c.set_editor_property("input_name", n)
        rows.append(c)
    code = _expr(m, unreal.MaterialExpressionCustom, -900, 0, code=FLIPBOOK_HLSL, inputs=rows,
                 output_type=unreal.CustomMaterialOutputType.CMOT_FLOAT2, description="AF sprite sheet")
    for n, e in inputs.items():
        mel.connect_material_expressions(e, "", code, n)
    tex = _expr(m, unreal.MaterialExpressionTextureSampleParameter2D, -550, 0, parameter_name="SheetMap",
                texture=_default_texture(s, "white"), sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
    mel.connect_material_expressions(code, "", tex, "UVs")
    pc = _expr(m, unreal.MaterialExpressionParticleColor, -550, 300)
    rgb = _mul(m, _mul(m, tex, "RGB", scal["Glow"], "", -250, 0), "", pc, "RGB", -100, 0)
    mel.connect_material_property(rgb, "", P.MP_EMISSIVE_COLOR)
    mel.connect_material_property(_mul(m, tex, "A", pc, "A", -250, 200), "", P.MP_OPACITY)
    return _finish_master(s, m)


BLEND = {"mask": "BLEND_MASKED", "blend": "BLEND_TRANSLUCENT", "additive": "BLEND_ADDITIVE"}


SENT = "AssetForgeSent"


def material_instance(s, spec, folder, name, parent):
    """Material instance of our master. Textures are refreshed on every send. The other values are written only when they
    changed in the forge since the last send, so tweaks made in Unreal survive."""
    path = s.claim(folder + "/" + name)
    fresh = not eal.does_asset_exist(path)
    if fresh:
        mi = tools.create_asset(name, folder, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
        mel.set_material_instance_parent(mi, parent)
    else:
        mi = eal.load_asset(path)
    sent = {} if fresh else json.loads(eal.get_metadata_tag(mi, SENT) or "{}")
    scalars = {k: float(v) for k, v in (spec.get("scalars") or {}).items()}
    vectors = {k: [float(x) for x in v] for k, v in (spec.get("vectors") or {}).items()}
    surface = [spec.get("blend") or "", bool(spec.get("two_sided")), float(spec.get("cutoff", 0.5))]
    for param, t in (spec.get("textures") or {}).items():
        tex = texture(s, t, folder + "/Textures", t["name"])
        if fresh or mel.get_material_instance_texture_parameter_value(mi, param) is None:
            mel.set_material_instance_texture_parameter_value(mi, param, tex)
    for param, v in scalars.items():
        if (sent.get("scalars") or {}).get(param) != v:
            mel.set_material_instance_scalar_parameter_value(mi, param, v)
    for param, v in vectors.items():
        if (sent.get("vectors") or {}).get(param) != v:
            mel.set_material_instance_vector_parameter_value(mi, param, unreal.LinearColor(*v))
    if sent.get("surface") != surface:
        kind, two_sided, cutoff = surface
        o = mi.get_editor_property("base_property_overrides")
        o.set_editor_property("override_blend_mode", bool(BLEND.get(kind)))
        o.set_editor_property("blend_mode", getattr(unreal.BlendMode, BLEND.get(kind) or "BLEND_OPAQUE"))
        o.set_editor_property("override_opacity_mask_clip_value", kind == "mask")
        o.set_editor_property("opacity_mask_clip_value", cutoff)
        o.set_editor_property("override_two_sided", two_sided)
        o.set_editor_property("two_sided", two_sided)
        mi.set_editor_property("base_property_overrides", o)
    mel.update_material_instance(mi)
    eal.set_metadata_tag(mi, SENT, json.dumps({"scalars": scalars, "vectors": vectors, "surface": surface}))
    return s.own(mi, "material")


def materials(s, item, folder):
    """{glTF material name: instance}"""
    if not item.get("materials"):
        return {}
    master = surface_master(s)
    return {m["slot"]: material_instance(s, m, folder, "MI_" + m["name"], master) for m in item["materials"]}


def _pick(mats, slot, index):
    slot = str(slot)
    if slot in mats:
        return mats[slot]
    plain = {re.sub(r"\W", "_", k): v for k, v in mats.items()}
    vals = list(mats.values())
    return plain.get(re.sub(r"\W", "_", slot)) or (vals[min(index, len(vals) - 1)] if vals else None)


def _keeps(current):
    """A slot the user already changed to a material of their own."""
    return current is not None and "/Engine/" not in current.get_path_name()


# ---------------------------------------------------------------- static meshes

def static_mesh(s, item, folder, base):
    o = item["options"]
    name = "SM_" + base
    path = s.claim(folder + "/" + name)
    again = s.finished(path)

    def setup(pipe):
        try_set(pipe, asset_name=name, import_offset_uniform_scale=float(item.get("scale", 1.0)))
        try_set(pipe.get_editor_property("common_meshes_properties"), recompute_tangents=True,
                force_all_mesh_as_type=unreal.InterchangeForceMeshType.IFMT_STATIC_MESH,
                vertex_color_import_option=unreal.InterchangeVertexColorImportOption.IVCIO_REPLACE)
        combine = getattr(unreal, "InterchangeCombineStaticMeshesBehavior", None)
        try_set(pipe.get_editor_property("mesh_pipeline"), collision=False,
                **({"combine_static_meshes_behavior": combine.ALL} if combine else {"combine_static_meshes": True}))
        try_set(pipe.get_editor_property("mesh_pipeline"), build_nanite=bool(o["nanite"]), generate_lightmap_u_vs=True, import_skeletal_meshes=False)
        try_set(pipe.get_editor_property("animation_pipeline"), import_animations=False)

    before = {}
    if again:
        for slot in eal.load_asset(path).get_editor_property("static_materials"):
            before[str(slot.get_editor_property("material_slot_name"))] = slot.get_editor_property("material_interface")
    mesh = next((x for x in interchange(item["file"], folder, setup) if isinstance(x, unreal.StaticMesh)), None)
    if mesh is None:
        raise RuntimeError("the file has no static mesh")
    s.own(mesh, "mesh")
    sub = subsystem("StaticMeshEditorSubsystem", "StaticMeshEditor")
    mats = materials(s, item, folder)
    for i, slot in enumerate(mesh.get_editor_property("static_materials")):
        slot_name = str(slot.get_editor_property("material_slot_name"))
        old = before.get(slot_name)
        want = old if _keeps(old) else _pick(mats, slot_name, i)
        if want:
            mesh.set_material(i, want)
    if not again:
        n = sub.get_nanite_settings(mesh)
        if bool(n.get_editor_property("enabled")) != bool(o["nanite"]):
            n.set_editor_property("enabled", bool(o["nanite"]))
            sub.set_nanite_settings(mesh, n)
        collision(sub, mesh, o["collision"])
    if o["lods"] and not o["nanite"]:
        opt = unreal.StaticMeshReductionOptions()
        opt.set_editor_property("auto_compute_lod_screen_size", False)
        opt.set_editor_property("reduction_settings", [unreal.StaticMeshReductionSettings(percent_triangles=t, screen_size=z)
                                                       for t, z in o["lods"]])
        sub.set_lods(mesh, opt)
    eal.set_metadata_tag(mesh, TAG + "Ready", "1")
    ext = mesh.get_bounds().box_extent
    item["facts"] = {"size_cm": [round(v * 2, 1) for v in (ext.x, ext.y, ext.z)], "vertices": sub.get_number_verts(mesh, 0),
                     "lods": sub.get_lod_count(mesh), "nanite": bool(sub.get_nanite_settings(mesh).get_editor_property("enabled")),
                     "collision_shapes": sub.get_simple_collision_count(mesh) + sub.get_convex_collision_count(mesh)}


def collision(sub, mesh, mode):
    if mode != "mesh":
        sub.remove_collisions(mesh)
    if mode == "box":
        sub.add_simple_collisions(mesh, unreal.ScriptCollisionShapeType.BOX)
    elif mode == "convex":
        if not sub.set_convex_decomposition_collisions(mesh, 4, 16, 100000):
            sub.add_simple_collisions(mesh, enum(unreal.ScriptCollisionShapeType, "NDOP26", "BOX"))
    elif mode == "mesh":
        body = mesh.get_editor_property("body_setup")
        if body:
            body.set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)


# ---------------------------------------------------------------- characters

def skeletal(s, item, folder, base):
    name = "SK_" + base
    path = s.claim(folder + "/" + name)
    again = s.finished(path)
    scale = float(item.get("scale", 1.0))
    before, old_skeleton = {}, None
    if eal.does_asset_exist(path):
        prev = eal.load_asset(path)
        old_skeleton = prev.get_editor_property("skeleton")
        before = {str(m.get_editor_property("material_slot_name")): m.get_editor_property("material_interface")
                  for m in prev.get_editor_property("materials")}

    def setup_mesh(pipe):
        try_set(pipe, import_offset_uniform_scale=scale)
        try_set(pipe.get_editor_property("common_meshes_properties"), recompute_tangents=True,
                force_all_mesh_as_type=unreal.InterchangeForceMeshType.IFMT_SKELETAL_MESH,
                vertex_color_import_option=unreal.InterchangeVertexColorImportOption.IVCIO_REPLACE)
        sk = pipe.get_editor_property("common_skeletal_meshes_and_animations_properties")
        try_set(sk, import_only_animations=False)
        if old_skeleton:
            try_set(sk, skeleton=old_skeleton)
        try_set(pipe.get_editor_property("mesh_pipeline"), import_skeletal_meshes=True, import_static_meshes=False,
                create_physics_asset=True, update_skeleton_reference_pose=True)
        try_set(pipe.get_editor_property("animation_pipeline"), import_animations=False)

    mesh = next((x for x in interchange(item["file"], folder, setup_mesh) if isinstance(x, unreal.SkeletalMesh)), None)
    if mesh is None:
        raise RuntimeError("the file has no skeletal mesh")
    s.own(mesh, "mesh")
    skeleton = mesh.get_editor_property("skeleton")
    mats = materials(s, item, folder)
    slots = []
    for i, m in enumerate(mesh.get_editor_property("materials")):
        slot_name = str(m.get_editor_property("material_slot_name"))
        old = before.get(slot_name)
        want = old if _keeps(old) else _pick(mats, slot_name, i)
        if want:
            m.set_editor_property("material_interface", want)
        slots.append(m)
    mesh.set_editor_property("materials", slots)
    eal.set_metadata_tag(mesh, TAG + "Ready", "1")
    s.own(skeleton, "skeleton")
    phys = mesh.get_editor_property("physics_asset")
    if phys and phys.get_path_name().startswith(folder):
        s.own(phys, "physics")

    clips = {}
    if item.get("anim_file"):
        afolder = folder + "/Animations"
        for clip in item["clips"]:
            s.claim("{}/{}".format(afolder, clip["asset"]))

        def setup_anim(pipe):
            try_set(pipe, import_offset_uniform_scale=scale)
            try_set(pipe.get_editor_property("common_skeletal_meshes_and_animations_properties"), import_only_animations=True,
                    skeleton=skeleton)
            try_set(pipe.get_editor_property("mesh_pipeline"), import_skeletal_meshes=False, import_static_meshes=False,
                    create_physics_asset=False)
            try_set(pipe.get_editor_property("animation_pipeline"), import_animations=True, import_bone_tracks=True)

        seqs = {x.get_name(): x for x in interchange(item["anim_file"], afolder, setup_anim) if isinstance(x, unreal.AnimSequence)}
        for clip in item["clips"]:
            seq = seqs.get(clip["asset"]) or (list(seqs.values())[0] if len(seqs) == 1 and len(item["clips"]) == 1 else None)
            if seq is None:
                s.warn("animation {} was not imported (got {})".format(clip["name"], ", ".join(sorted(seqs)[:4])))
                continue
            try_set(seq, enable_root_motion=bool(clip.get("root_motion")))
            clips[clip["name"]] = s.own(seq, "animation")
    ext = mesh.get_bounds().box_extent
    item["facts"] = {"size_cm": [round(v * 2, 1) for v in (ext.x, ext.y, ext.z)], "animations": len(clips)}
    if item["options"].get("ik_rig"):
        ik_rig(s, item, folder, base, mesh)
    starter = item["options"].get("starter") or "none"
    if starter != "none":
        import importlib.util as util
        spec = util.spec_from_file_location("forge_unreal_character", os.path.join(os.path.dirname(__file__), "unreal_character.py"))
        mod = util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.build(s, item, folder, base, mesh, skeleton, clips, starter)


MANNEQUIN = ("/Game/Characters/Mannequins/Meshes/SKM_Manny_Simple", "/Game/Characters/Mannequins/Meshes/SKM_Quinn_Simple",
             "/Game/Characters/Mannequins/Meshes/SKM_Manny", "/Game/Characters/Mannequins/Meshes/SKM_Quinn")


def _make_ik_rig(s, folder, name, mesh):
    path = s.claim(folder + "/" + name)
    if eal.does_asset_exist(path):
        return s.own(eal.load_asset(path), "ik_rig")
    rig = tools.create_asset(name, folder, unreal.IKRigDefinition, unreal.IKRigDefinitionFactory())
    c = unreal.IKRigController.get_controller(rig)
    c.set_skeletal_mesh(mesh)
    if not c.apply_auto_generated_retarget_definition():
        s.warn("Unreal did not recognise the skeleton: set the retarget chains of {} by hand".format(name))
    c.apply_auto_fbik()
    return s.own(rig, "ik_rig")


def ik_rig(s, item, folder, base, mesh):
    """IK Rig of the character and, when the project has the UE5 mannequin, a retargeter ready to bring its animations."""
    try:
        rig = _make_ik_rig(s, folder, "IK_" + base, mesh)
        source = next((p for p in MANNEQUIN if eal.does_asset_exist(p)), None)
        if source is None:
            return
        src_mesh = eal.load_asset(source)
        src_rig = s.shared(_make_ik_rig, s, SHARED, "IK_AF_Mannequin", src_mesh)
        name = "RTG_Mannequin_To_" + base
        path = s.claim(folder + "/" + name)
        if eal.does_asset_exist(path):
            rtg = eal.load_asset(path)
        else:
            rtg = tools.create_asset(name, folder, unreal.IKRetargeter, unreal.IKRetargetFactory())
            c = unreal.IKRetargeterController.get_controller(rtg)
            S, T = unreal.RetargetSourceOrTarget.SOURCE, unreal.RetargetSourceOrTarget.TARGET
            c.set_ik_rig(S, src_rig)
            c.set_ik_rig(T, rig)
            c.set_preview_mesh(S, src_mesh)
            c.set_preview_mesh(T, mesh)
            if hasattr(c, "add_default_ops"):
                if c.get_num_retarget_ops() == 0:
                    c.add_default_ops()
                c.assign_ik_rig_to_all_ops(S, src_rig)
                c.assign_ik_rig_to_all_ops(T, rig)
            c.auto_map_chains(unreal.AutoMapChainType.FUZZY, True)
            c.auto_align_all_bones(T)
        s.own(rtg, "retargeter")
        wanted = item["options"].get("mannequin_animations") or []
        found = [eal.find_asset_data(p) for p in wanted if eal.does_asset_exist(p)]
        for p in wanted:
            if not eal.does_asset_exist(p):
                s.warn("animation not found in the project: {}".format(p))
        if found:
            place, prefix = folder + "/Animations/FromMannequin", "A_{}_".format(base)
            for d in found:                       # the ones of the last send are replaced, never someone else's
                s.claim("{}/{}{}".format(place, prefix, d.asset_name))
            made = unreal.IKRetargetBatchOperation.duplicate_and_retarget(
                found, src_mesh, mesh, rtg, prefix=prefix, target_path=place, include_referenced_assets=False, overwrite_existing_files=True)
            for d in made or []:
                a = d.get_asset() if hasattr(d, "get_asset") else d
                if a:
                    s.own(a, "animation")
    except Refused:
        raise
    except Exception as e:
        s.warn("IK Rig / retargeter: {}".format(e))
        s.log.append(traceback.format_exc())


# ---------------------------------------------------------------- textures, sounds, sprites, effects

def texture_item(s, item, folder, base):
    materials(s, item, folder)
    for t in item.get("textures") or []:
        texture(s, t, folder, t["name"])


def sound(s, item, folder, base):
    path = folder + "/S_" + base
    again = eal.does_asset_exist(path)
    wave = import_file(s, item["file"], folder, "S_" + base)
    if not again:
        try_set(wave, looping=bool(item["options"].get("loop")))
    s.own(wave, "sound")
    item["facts"] = {"duration": round(float(wave.get_editor_property("duration")), 3)}


def _sprite(s, folder, name, tex, ppu, uv, size):
    path = s.claim(folder + "/" + name)
    fresh = not eal.does_asset_exist(path)
    sp = tools.create_asset(name, folder, unreal.PaperSprite, unreal.PaperSpriteFactory()) if fresh else eal.load_asset(path)
    sp.set_editor_property("source_texture", tex)
    sp.set_editor_property("source_uv", unreal.Vector2D(*uv))
    sp.set_editor_property("source_dimension", unreal.Vector2D(*size))
    if fresh:
        try_set(sp, pixels_per_unreal_unit=float(ppu), pivot_mode=unreal.SpritePivotMode.BOTTOM_CENTER,
                default_material=unreal.load_asset("/Paper2D/MaskedUnlitSpriteMaterial"))
    return s.own(sp, "sprite")


def sprite(s, item, folder, base):
    sheet = dict(item["sheet"], use="sprite")
    tex = texture(s, sheet, folder, "T_" + base)
    if not hasattr(unreal, "PaperSprite"):
        s.warn("the Paper2D plugin is off in this project: only the texture was imported")
        return
    ppu = item["options"].get("pixels_per_unit") or 1.0
    frames = item.get("frames") or []
    if not frames:
        _sprite(s, folder, "SPR_" + base, tex, ppu, (0, 0), sheet["size"])
        return
    keys = []
    for i, f in enumerate(frames):
        k = unreal.PaperFlipbookKeyFrame()
        k.set_editor_property("sprite", _sprite(s, folder + "/Frames", "SPR_{}_{:03d}".format(base, i), tex, ppu,
                                                (f["x"], f["y"]), (f["w"], f["h"])))
        k.set_editor_property("frame_run", int(f.get("run", 1)))
        keys.append(k)
    path = s.claim("{}/FB_{}".format(folder, base))
    fb = eal.load_asset(path) if eal.does_asset_exist(path) else tools.create_asset(
        "FB_" + base, folder, unreal.PaperFlipbook, unreal.PaperFlipbookFactory())
    fb.set_editor_property("key_frames", keys)
    fb.set_editor_property("frames_per_second", float(item.get("fps", 12)))
    s.own(fb, "flipbook")
    item["facts"] = {"frames": len(frames)}


def effect(s, item, folder, base):
    material_instance(s, item["effect"], folder, "MI_FX_" + base, flipbook_master(s))


KINDS = {"static": static_mesh, "skeletal": skeletal, "texture": texture_item, "sound": sound, "sprite": sprite, "effect": effect}


def _manifest(items, project):
    """Content/AssetForge/asset-forge.json: what came from where (travels with the project's source control)."""
    content = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir())
    path = os.path.join(content, "AssetForge", "asset-forge.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data["about"] = "Written by Asset Forge: the assets it created in this project. Everything outside this list is yours."
    rows = data.setdefault("assets", {})
    folders = data.setdefault("folders", {}).setdefault(project, {})
    for it in items:
        if it.get("assets"):
            folders[it["slug"]] = it["path"]
        for a in it.get("assets", []):
            rows[a["path"]] = {"project": project, "ref": it["ref"], "class": a["class"], "role": a["role"]}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(path + ".tmp", path)
    return path


def main(job_path):
    with open(job_path, encoding="utf-8") as f:
        job = json.load(f)
    s = Session(job)
    result = {"ok": False, "engine": unreal.SystemLibrary.get_engine_version(), "items": [], "log": s.log}
    try:
        for item in job["items"]:
            s.item = row = {"ref": item["ref"], "slug": item["slug"], "path": item["path"], "name": item["name"], "folder": job["root"] + "/" + item["path"], "assets": [], "ok": False}
            try:
                KINDS[item["kind"]](s, item, row["folder"], camel(item["path"].split("/")[-1]))
                row["ok"] = True
            except Refused as e:
                row["error"] = str(e)
            except Exception as e:
                row["error"] = "{}: {}".format(type(e).__name__, e)
                s.log.append(traceback.format_exc())
            row["facts"] = item.get("facts") or {}
            s.save()
            s.item = None
            result["items"].append(row)
        result["manifest"] = _manifest(result["items"], job["project"])
        result["ok"] = all(r["ok"] for r in result["items"])
    except Exception:
        result["error"] = traceback.format_exc()
    out = os.path.join(os.path.dirname(job_path), "result.json")
    with open(out + ".tmp", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, default=str)
    os.replace(out + ".tmp", out)
    return result
