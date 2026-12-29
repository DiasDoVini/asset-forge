"""Downloaded or unpacked files -> the files of an ordinary asset, the same ones the pipelines write."""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..i18n import tr
from ..pipeline import ImportContext, NotApplicable, OutputFile, get_registry
from . import gltf, hdr, licenses

if TYPE_CHECKING:
    from ..assets import AssetVersion
    from ..project import Project

Made = tuple[list[OutputFile], str, str, dict[str, Any]]        # files, modality, kind, extra


def origin(provider: str, title: str, author: str, license_id: str, url: str, **more: Any) -> dict[str, Any]:
    """What every asset of the library remembers (extra.origin): where it came from and under which license."""
    lic = licenses.get(license_id)
    return {"provider": provider, "title": title, "author": author, "license": lic.id, "license_name": more.pop("license_name", "") or lic.name,
            "license_url": more.pop("license_url", "") or lic.url, "url": url,
            "retrieved": datetime.now(timezone.utc).strftime("%Y-%m-%d"), **{k: v for k, v in more.items() if v}}


def _importer(src: Path, project: "Project", d: Path, slug: str, version: int, name: str) -> Made | None:
    """Runs the format's own importer (the one of "Import file") into the version folder."""
    for imp in get_registry().importers_for(src):
        ctx = ImportContext(project=project, src=src, version_dir=d, slug=slug, version=version, name=name,
                            meta={"modality": imp.modality, "kind": imp.kind})
        try:
            files = imp.run(ctx)
        except NotApplicable:
            continue
        return files, ctx.meta.get("modality", imp.modality), ctx.meta.get("kind", imp.kind), ctx.meta.get("extra", {})
    return None


def model(src: Path, project: "Project", d: Path, slug: str, version: int, name: str, picture: Path | None = None) -> Made:
    made = None
    tmp = d / "packed.glb"
    if src.suffix.lower() == ".gltf":
        src = gltf.pack(src, tmp)
    try:
        made = _importer(src, project, d, slug, version, name)
    finally:
        tmp.unlink(missing_ok=True)
    if made is None:
        dest = d / f"model{src.suffix.lower()}"
        shutil.copyfile(src, dest)
        made = [OutputFile(dest)], "3d", "mesh", {}
    files, modality, kind, extra = made
    if not any(f.role == "preview" for f in files) and (pv := _mesh_preview(files[0].path, d, picture)):
        files.append(OutputFile(pv, "preview", "image/png"))
    return files, modality, kind, extra


def _mesh_preview(mesh: Path, d: Path, picture: Path | None) -> Path | None:
    dest = d / "preview.png"
    try:
        from forge_3d.geometry.io import load_mesh
        from forge_3d.geometry.render import render_view

        render_view(load_mesh(mesh), 35, 22, 384).save(dest)
        return dest
    except Exception:  # noqa: BLE001 (a model without a picture is still a good model)
        pass
    if picture:
        try:
            from PIL import Image

            im = Image.open(picture).convert("RGBA")
            im.thumbnail((512, 512))
            im.save(dest)
            return dest
        except Exception:  # noqa: BLE001
            return None
    return None


def material(maps: dict[str, Path], d: Path, size_mm: list[float] | None = None) -> Made:
    """A PBR set with the names and formats of 2d.material, so that maps, engines and editors take it as one of ours:
    albedo.png (primary), normal.png (OpenGL), roughness.png, ao.png, height.png, metallic.png, opacity.png."""
    from PIL import Image, ImageOps

    if "albedo" not in maps:
        raise ValueError(tr("this material has no color texture"))
    files, names = [], {}
    size = None
    for name in ("albedo", "normal", "normal_dx", "roughness", "ao", "height", "metallic", "opacity"):
        src = maps.get(name)
        if src is None or (name == "normal_dx" and "normal" in names):
            continue
        im = Image.open(src)
        im.load()
        if name in ("albedo", "normal", "normal_dx"):
            im = im.convert("RGB")
        elif im.mode in ("I", "I;16", "I;16B", "F"):          # 16-bit height: to 8 without clipping
            im = im.point(lambda v: v / 257).convert("L") if im.mode != "F" else im.convert("L")
        else:
            im = im.convert("L")
        if name == "normal_dx":
            r, g, b = im.split()
            im, name = Image.merge("RGB", (r, ImageOps.invert(g), b)), "normal"
        size = size or im.size
        im.save(d / f"{name}.png", compress_level=4)
        names[name] = f"{name}.png"
        files.append(OutputFile(d / f"{name}.png", "primary" if name == "albedo" else "texture", "image/png"))
    _material_preview(d, names).save(d / "preview.png")
    files.append(OutputFile(d / "preview.png", "preview", "image/png"))
    (d / "material.json").write_text(json.dumps({**names, "normal_format": "opengl"}, indent=2), encoding="utf-8")
    files.append(OutputFile(d / "material.json", "part", "application/json"))
    extra: dict[str, Any] = {"material": {"normal_format": "opengl", "maps": sorted(names)}, "size": list(size or (0, 0))}
    if size_mm:
        extra["material"]["size_m"] = [round(x / 1000, 3) for x in size_mm[:2]]
    return files, "2d", "image", extra


def _material_preview(d: Path, names: dict[str, str]):
    from PIL import Image

    def small(name: str, mode: str):
        return Image.open(d / names[name]).convert(mode).resize((512, 512), Image.LANCZOS)

    albedo = small("albedo", "RGBA")
    if "normal" in names:
        try:
            from forge_2d.surface import lit_preview

            albedo = lit_preview(albedo, small("normal", "RGB"))
        except ImportError:
            pass
    return albedo.convert("RGB")


def sky(src: Path, d: Path, picture: Path | None = None) -> Made:
    """An HDRI: sky.hdr / sky.exr (primary) and a tone-mapped picture of the whole panorama."""
    from PIL import Image

    dest = d / f"sky{src.suffix.lower()}"
    shutil.copyfile(src, dest)
    files = [OutputFile(dest, "primary", "image/vnd.radiance" if dest.suffix == ".hdr" else "image/x-exr")]
    im = None
    if picture:
        im = Image.open(picture).convert("RGB")
    elif dest.suffix == ".hdr":
        im = hdr.picture(hdr.read(dest))
    if im is not None:
        im.thumbnail((1024, 512))
        im.save(d / "preview.png")
        files.append(OutputFile(d / "preview.png", "preview", "image/png"))
    return files, "3d", "hdri", {"hdri": {"format": dest.suffix[1:]}}


def image(src: Path, d: Path) -> Made:
    from PIL import Image

    im = Image.open(src)
    im.load()
    alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
    if src.suffix.lower() in (".tga", ".bmp"):
        dest = d / "image.png"
        im.save(dest)
    else:
        dest = d / f"image{src.suffix.lower()}"
        shutil.copyfile(src, dest)
    return [OutputFile(dest)], "2d", "sprite" if alpha and max(im.size) <= 512 else "image", {"size": list(im.size)}


def sound(src: Path, project: "Project", d: Path, slug: str, version: int, name: str) -> Made:
    made = _importer(src, project, d, slug, version, name)
    if made is None:
        dest = d / f"audio{src.suffix.lower()}"
        shutil.copyfile(src, dest)
        made = [OutputFile(dest)], "audio", "sfx", {}
    return made


def make(kind: str, src: Any, project: "Project", d: Path, slug: str, version: int, name: str, picture: Path | None = None) -> Made:
    if kind == "model":
        return model(src, project, d, slug, version, name, picture)
    if kind == "material":
        return material(src, d)
    if kind == "hdri":
        return sky(src, d, picture)
    if kind == "sound":
        return sound(src, project, d, slug, version, name)
    return image(src, d)


def create(project: "Project", kind: str, src: Any, name: str, source: dict[str, Any], folder: str,
           tags: list[str], picture: Path | None = None) -> "AssetVersion":
    """A whole asset from one piece of a pack."""
    store = project.store
    slug = store.unique_slug(name)
    n, d = store.reserve_version(slug)
    try:
        files, modality, akind, extra = make(kind, src, project, d, slug, n, name, picture)
        av = store.finalize(slug, n, [(f.path, f.role, f.mime) for f in files], modality=modality, kind=akind, name=name,
                            tags=tags, pipeline="library.import_pack", extra={**extra, "origin": source})
        store.set_meta(slug, folder=folder)
        return av
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        store.discard_reserved(slug, n)
        raise
