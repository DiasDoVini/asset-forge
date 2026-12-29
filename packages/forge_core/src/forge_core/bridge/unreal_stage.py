"""Prepares forge assets for Unreal: copies/converts files to a staging folder and describes them in job.json.

Nothing here talks to the engine. The importer that runs inside Unreal (engine_scripts/unreal_import.py) only sees
plain PNG/WAV/GLB files and this description.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, Field

from ..i18n import tr
from ..pipeline import get_registry
from . import BridgeError
from .glb import Glb, camel, extract_materials

ROOT = "/Game/AssetForge"
UNIT_TO_M = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254}
NANITE_FROM = 20000          # triangles; below this plain LODs are cheaper


class UnrealOptions(BaseModel):
    """How assets become Unreal assets. The defaults are chosen per asset; everything here is optional."""

    collision: Literal["auto", "none", "box", "convex", "mesh"] = Field(
        "auto", description="collision of static meshes. auto: convex pieces; mesh: the triangles themselves (static scenery only)")
    nanite: Literal["auto", "on", "off"] = Field(
        "auto", description="auto: on for dense opaque meshes, off in projects that use forward rendering (most VR projects)")
    lods: bool = Field(True, description="creates simplified versions for distance when Nanite is off")
    scale: float = Field(1.0, gt=0, le=1000, description="extra scale; the project's units are already converted to centimeters")
    ik_rig: bool = Field(True, description="characters: creates the IK Rig and, if the project has the UE5 mannequin, a retargeter")
    character: Literal["none", "third_person", "vr", "both"] = Field(
        "none", description="characters: also creates a playable Blueprint. third_person: camera behind, keyboard and "
                            "gamepad; vr: headset camera and motion controllers")
    mannequin_animations: list[str] = Field(
        [], description="characters: Unreal paths of mannequin animations to copy to this character, e.g. "
                        "/Game/Characters/Mannequins/Anims/Unarmed/Jump/MM_Jump")
    loop_sound: bool | None = Field(None, description="sounds: loop. Empty = only music and ambience")
    pixels_per_unit: float | None = Field(None, gt=0, le=1000, description="sprites: pixels per centimeter in the world (empty = the "
                                                                          "project's setting, or 1)")
    flipbook_frames: int = Field(16, ge=4, le=64, description="effects: frames rendered into the sprite sheet")


class StagedJob(BaseModel):
    dir: str
    job: str
    items: list[dict[str, Any]]


def asset_path(folder: str, slug: str) -> str:
    """Folder of an asset under the project root: the forge folders, then the asset. Always plain ASCII identifiers."""
    parts = [camel(p) for p in re.split(r"[\\/]+", folder or "") if camel(p) != "Asset" or p.strip().lower() == "asset"]
    return "/".join([*parts, camel(slug)])


def project_root(project_slug: str) -> str:
    return f"{ROOT}/{camel(project_slug)}"


def stage(project, refs: list[str], out: Path, options: UnrealOptions | None = None, *, forward_shading: bool = False,
          known: dict[str, str] | None = None) -> StagedJob:
    """`known` = {asset slug: folder it already has in the Unreal project}, so that moving an asset between forge folders
    does not create a second copy in the game."""
    if not refs:
        raise BridgeError(tr("choose at least one asset"))
    o = options or UnrealOptions()
    out.mkdir(parents=True, exist_ok=True)
    items = []
    for i, ref in enumerate(dict.fromkeys(refs)):
        try:
            av = project.store.get(ref)
        except (FileNotFoundError, ValueError) as e:
            raise BridgeError(str(e)) from None
        d = out / f"{i:03d}"
        d.mkdir(exist_ok=True)
        item = _item(project, av, d, o, forward_shading)
        folder = project.store.get_meta(av.slug).folder
        items.append({"ref": av.ref, "slug": av.slug, "name": av.name or av.slug, "path": (known or {}).get(av.slug) or asset_path(folder, av.slug), **item})
    paths: dict[str, str] = {}
    for it in items:                       # two assets that differ only in punctuation would land on the same folder
        other = paths.setdefault(it["path"].lower(), it["slug"])
        if other != it["slug"]:
            raise BridgeError(tr("'{a}' and '{b}' would get the same name in Unreal: rename one of them", a=other, b=it["slug"]))
    defaults = _defaults(out)
    job = {"root": project_root(project.slug), "project": project.slug, "defaults": defaults, "items": items}
    p = out / "job.json"
    p.write_text(json.dumps(job, indent=1), encoding="utf-8")
    return StagedJob(dir=out.as_posix(), job=p.as_posix(), items=items)


def _defaults(out: Path) -> dict[str, str]:
    d = {}
    for key, color in (("white", (255, 255, 255)), ("data", (255, 255, 255)), ("normal", (128, 128, 255))):
        f = out / f"default_{key}.png"
        Image.new("RGB", (4, 4), color).save(f)
        d[key] = f.as_posix()
    return d


def _item(project, av, d: Path, o: UnrealOptions, forward: bool) -> dict[str, Any]:
    primary = av.primary()
    if primary is None:
        raise BridgeError(tr("{ref} has no main file", ref=av.ref))
    src = project.store.file_path(av, primary)
    ext = src.suffix.lower()
    if av.modality == "3d" or ext in (".glb", ".gltf"):
        return _mesh(project, av, src, d, o, forward)
    if av.modality == "audio" or ext in (".wav", ".ogg", ".flac", ".mp3"):
        return _sound(av, src, d, o)
    if av.modality == "vfx":
        return _effect(project, av, d, o)
    files = {f.path: project.store.file_path(av, f) for f in av.files}
    if "material.json" in files or "material" in av.extra:
        return _material(av, files, d)
    if "animation.json" in files:
        return _flipbook(project, av, files["animation.json"], d, o)
    if ext in (".png", ".webp", ".jpg", ".jpeg", ".tga", ".bmp"):
        return _image(project, av, src, d, o)
    raise BridgeError(tr("{ref}: '{kind}' cannot be sent to Unreal. Maps have their own exporter; videos go in as files", ref=av.ref, kind=av.kind))


def _style(project, section: str) -> dict[str, Any]:
    return project.style_for(section) or {}


def _mesh(project, av, src: Path, d: Path, o: UnrealOptions, forward: bool) -> dict[str, Any]:
    if src.suffix.lower() not in (".glb", ".gltf"):
        glbs = [project.store.file_path(av, f) for f in av.files if f.path.lower().endswith(".glb")]
        if not glbs:
            raise BridgeError(tr("{ref} has no GLB file: open and save it in the forge once (3d.convert) before sending", ref=av.ref))
        src = glbs[0]
    glb = Glb(src)
    tris = glb.triangles()
    if not tris:
        raise BridgeError(tr("{ref} has no triangles", ref=av.ref))
    base = camel(av.slug)
    units = _style(project, "3d").get("units", "m")
    unit = UNIT_TO_M.get(units, 1.0) if av.kind != "print" else 0.001
    mats, warn = extract_materials(glb, d / "textures", base)
    warnings = [tr("the texture tiling stored in the file is not carried over: set Tiling in the material instance")] if warn else []
    item: dict[str, Any] = {"scale": unit * o.scale, "materials": mats, "triangles": tris, "warnings": warnings}
    if glb.skinned:
        mesh, anim = d / f"SK_{base}.glb", d / f"A_{base}_.glb"
        shutil.copyfile(src, mesh)
        clips = []
        if glb.animations:
            shutil.copyfile(src, anim)
            info = _clip_info(project, av)
            for n in glb.animations:
                c = info.get(n, {})
                clips.append({"name": n, "asset": re.sub(r"[^A-Za-z0-9_]", "_", f"A_{base}_{n}"), "loop": bool(c.get("loop", True)),
                              "root_motion": bool(c.get("root_motion")), "duration": c.get("duration")})
        return {**item, "kind": "skeletal", "file": mesh.as_posix(), "anim_file": anim.as_posix() if clips else None, "clips": clips,
                "options": {"ik_rig": o.ik_rig, "starter": o.character, "mannequin_animations": o.mannequin_animations}}
    if glb.animations:
        warnings.append(tr("moving parts without bones are sent as a single still mesh"))
    dst = d / f"SM_{base}.glb"
    shutil.copyfile(src, dst)
    see_through = any(m["blend"] == "blend" for m in mats)
    nanite = o.nanite == "on" or (o.nanite == "auto" and tris >= NANITE_FROM and not forward and not see_through)
    if nanite and see_through:
        nanite = False
        warnings.append(tr("Nanite does not support see-through materials: it was left off"))
    lods = [[1.0, 1.0], [0.5, 0.4], [0.2, 0.15]] if o.lods and not nanite and tris >= 1500 else []
    return {**item, "kind": "static", "file": dst.as_posix(),
            "options": {"collision": "convex" if o.collision == "auto" else o.collision, "nanite": nanite, "lods": lods}}


def _clip_info(project, av) -> dict[str, dict[str, Any]]:
    f = next((x for x in av.files if x.path == "clips.json"), None)
    if f is None:
        return {}
    try:
        return {c["name"]: c for c in json.loads(project.store.file_path(av, f).read_text(encoding="utf-8")).get("clips", [])}
    except (OSError, ValueError, KeyError):
        return {}


def _sound(av, src: Path, d: Path, o: UnrealOptions) -> dict[str, Any]:
    dst = d / f"S_{camel(av.slug)}.wav"
    if src.suffix.lower() == ".wav":
        shutil.copyfile(src, dst)
    else:
        from ..safety import _ffmpeg

        exe = _ffmpeg()
        if not exe:
            raise BridgeError(tr("{ref}: ffmpeg is needed to convert {ext} to WAV", ref=av.ref, ext=src.suffix))
        r = subprocess.run([exe, "-y", "-v", "error", "-i", str(src), "-c:a", "pcm_s16le", str(dst)], capture_output=True, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode:
            raise BridgeError(tr("could not convert {name}: {error}", name=src.name, error=r.stderr.strip()[-300:]))
    loop = o.loop_sound if o.loop_sound is not None else av.kind in ("music", "ambience")
    return {"kind": "sound", "file": dst.as_posix(), "options": {"loop": loop}, "warnings": []}


def _material(av, files: dict[str, Path], d: Path) -> dict[str, Any]:
    base = camel(av.slug)
    opengl = ((av.extra.get("material") or {}).get("normal_format", "opengl")) == "opengl"
    tex: dict[str, dict[str, Any]] = {}

    def put(param: str, suffix: str, use: str, im: Image.Image) -> None:
        f = d / f"T_{base}_{suffix}.png"
        im.save(f)
        tex[param] = {"file": f.as_posix(), "name": f.stem, "use": use, "opengl": opengl}

    put("BaseColorMap", "BaseColor", "color", Image.open(files["albedo.png"]).convert("RGB"))
    size = Image.open(files["albedo.png"]).size
    if "normal.png" in files:
        put("NormalMap", "Normal", "normal", Image.open(files["normal.png"]).convert("RGB"))
    grey = [Image.open(files[n]).convert("L").resize(size) if n in files else Image.new("L", size, v)
            for n, v in (("ao.png", 255), ("roughness.png", 255), ("metallic.png", 255))]
    put("ORMMap", "ORM", "data", Image.merge("RGB", grey))
    extra = []
    if "height.png" in files:
        f = d / f"T_{base}_Height.png"
        Image.open(files["height.png"]).convert("L").save(f)
        extra.append({"file": f.as_posix(), "name": f.stem, "use": "height"})
    scalars = {"Roughness": 1.0 if "roughness.png" in files else 0.8, "Metallic": 1.0 if "metallic.png" in files else 0.0}
    return {"kind": "texture", "textures": extra, "options": {}, "warnings": [],
            "materials": [{"slot": "material", "name": base, "textures": tex, "scalars": scalars, "vectors": {}, "blend": ""}]}


def _is_pixel(project, av) -> bool:
    return av.modality == "pixel" or "pixel" in av.extra or str(av.pipeline or "").startswith(("pixel.", "2d.pixel"))


def _ppu(project, o: UnrealOptions) -> float:
    return float(o.pixels_per_unit or _style(project, "2d").get("unreal_pixels_per_unit") or 1.0)


def _image(project, av, src: Path, d: Path, o: UnrealOptions) -> dict[str, Any]:
    im = Image.open(src)
    im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else "RGB")
    cut = im.mode == "RGBA" and im.getchannel("A").getextrema()[0] < 255
    name = f"T_{camel(av.slug)}"
    f = d / f"{name}.png"
    (im if cut else im.convert("RGB")).save(f)
    if cut or _is_pixel(project, av):
        return {"kind": "sprite", "sheet": {"file": f.as_posix(), "size": list(im.size), "pixel": _is_pixel(project, av)}, "frames": [],
                "options": {"pixels_per_unit": _ppu(project, o)}, "warnings": []}
    normal = "normal" in av.slug.split("-") or av.kind == "normal"
    return {"kind": "texture", "materials": [], "options": {}, "warnings": [],
            "textures": [{"file": f.as_posix(), "name": name, "use": "normal" if normal else "color"}]}


def _flipbook(project, av, js: Path, d: Path, o: UnrealOptions) -> dict[str, Any]:
    data = json.loads(js.read_text(encoding="utf-8"))
    frames = [Image.open(js.parent / f["file"]).convert("RGBA") for f in data["frames"]]
    if not frames:
        raise BridgeError(tr("{ref} has no frames", ref=av.ref))
    w, h = max(f.width for f in frames), max(f.height for f in frames)
    cols = min(len(frames), max(1, math.ceil(math.sqrt(len(frames) * h / w))))
    rows = math.ceil(len(frames) / cols)
    warnings = []
    k = min(1.0, 8192 / (cols * w), 8192 / (rows * h))
    if k < 1:
        frames = [f.resize((max(1, int(f.width * k)), max(1, int(f.height * k)))) for f in frames]
        w, h = max(f.width for f in frames), max(f.height for f in frames)
        warnings.append(tr("the frames were reduced so that the sheet fits in 8192 px"))
    sheet = Image.new("RGBA", (cols * w, rows * h))
    fps = float(data.get("fps") or 12)
    out = []
    for i, f in enumerate(frames):
        x, y = i % cols * w, i // cols * h
        sheet.paste(f, (x + (w - f.width) // 2, y + h - f.height))
        ms = data["frames"][i].get("duration") or 1000 / fps
        out.append({"x": x, "y": y, "w": w, "h": h, "run": max(1, round(ms * fps / 1000))})
    p = d / f"T_{camel(av.slug)}.png"
    sheet.save(p)
    return {"kind": "sprite", "sheet": {"file": p.as_posix(), "size": list(sheet.size), "pixel": _is_pixel(project, av)}, "frames": out,
            "fps": fps, "options": {"pixels_per_unit": _ppu(project, o) * k}, "warnings": warnings}


def _effect(project, av, d: Path, o: UnrealOptions) -> dict[str, Any]:
    """Shaders and particles become a sprite sheet played by a material: it looks like the preview and is cheap in VR."""
    from ..export import run_export

    if "vfx.flipbook" not in get_registry().exporters:
        raise BridgeError(tr("the effects package is not installed"))
    n = o.flipbook_frames
    cols = math.ceil(math.sqrt(n))
    data = json.loads(next(project.store.file_path(av, f) for f in av.files if f.role == "primary").read_text(encoding="utf-8"))
    blend = data.get("blend") or ("add" if data.get("emitters") and all(e.get("blend") == "add" for e in data["emitters"]) else "alpha")
    duration = float(data.get("duration") or 1.0)
    files = run_export(project, av.ref, "vfx.flipbook", {"frames": n, "size": 256, "columns": cols, "format": "sheet"}, d / "sheet")
    png = next(f for f in files if f.suffix == ".png")
    rows = Image.open(png).height // 256
    base = camel(av.slug)
    f = d / f"T_{base}_Sheet.png"
    shutil.copyfile(png, f)
    return {"kind": "effect", "options": {}, "warnings": [],
            "effect": {"slot": "effect", "name": base, "blend": "additive" if blend == "add" else "blend", "two_sided": True, "vectors": {},
                       "scalars": {"Rows": rows, "Columns": cols, "FramesPerSecond": n / max(0.05, duration), "Glow": 1.0},
                       "textures": {"SheetMap": {"file": f.as_posix(), "name": f.stem, "use": "color"}}}}
