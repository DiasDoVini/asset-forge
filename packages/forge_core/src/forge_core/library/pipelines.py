"""Jobs of the library: add an item, import a downloaded pack, put a material on a model."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from ..i18n import tr
from ..pipeline import Cancelled, Context, Modality, OutputFile, Pipeline, PipelineParams
from ..project import normalize_folder
from . import archive, ingest, licenses, net, packs, service

ItemType = Literal["model", "material", "hdri", "sound", "image"]


class AddParams(PipelineParams):
    item: str = Field(description="id of the item, as library_search returns it (e.g. polyhaven:Barrel_01)")
    variant: str | None = Field(None, description="version or resolution (e.g. 1k, 2k, 1K-JPG); empty = a balanced one")
    folder: str = Field("", description="folder for the pieces, when the item is a whole pack")


class PackParams(PipelineParams):
    file: str = Field(description="path of the .zip (or of one .glb, .hdr, .wav, .png file) you downloaded")
    title: str = Field("", description="name of the pack; empty = recognised from its files")
    author: str = Field("", description="who made it; empty = recognised from its files")
    license: str = Field("", description="cc0, cc-by-4.0, cc-by-3.0, cc-by-sa-4.0, cc-by-sa-3.0, cc-by-nc-4.0, oga-by-3.0, mit, qal, "
                                         "sonniss-gdc, fab-standard, custom or own; empty = recognised from its files")
    url: str = Field("", description="page it came from")
    types: list[ItemType] = Field(default_factory=list, description="what to import; empty = what fits the pack")
    folder: str = Field("", description="folder for the pieces; empty = Library/name of the pack")
    match: str = Field("", description="only the files with this text in their name")
    limit: int = Field(200, ge=1, le=packs.MAX_ITEMS, description="most pieces to import at once")


def _unpack(ctx: Context, src: Path, dest: Path, only: set[str] | None, start: float, end: float) -> list[Path]:
    try:
        return archive.extract(src, dest, only, lambda f: ctx.progress(start + (end - start) * f, tr("unpacking")), lambda: ctx.cancelled)
    except InterruptedError:
        raise Cancelled() from None


class AddFromLibrary(Pipeline):
    id = "library.add"
    title = "Add from the library"
    description = ("Downloads one item of the free asset library (model, PBR material, HDRI sky or a whole pack) and saves it as an "
                   "ordinary asset, with its source and license recorded.")
    resources = {"cpu"}
    Params = AddParams
    accepts_input = False

    def default_slug(self, params: AddParams) -> str:
        return re.sub(r"[_/]+", " ", params.item.partition(":")[2]) or "library"

    def run(self, ctx: Context, params: AddParams) -> list[OutputFile]:
        ctx.progress(0.01, tr("asking the source"))
        it = service.item(params.item)
        if not it.variants:
            raise ValueError(tr("the source has no file of {name} that can be used here", name=it.title))
        v = it.variant(params.variant)
        ctx.log(f"{it.title}: {v.label}, {len(v.files)} file(s), {v.size / 1e6:.1f} MB, {licenses.get(it.license).name}")
        try:
            files = net.fetch_all(v.files, lambda f, name: ctx.progress(0.02 + 0.68 * f, tr("downloading {name}", name=name)),
                                  lambda: ctx.cancelled)
        except net.Interrupted:
            raise Cancelled() from None
        source = ingest.origin(it.provider, it.title, it.author, it.license, it.url, item=it.id, variant=v.id,
                               source=service.provider(it.provider).title,
                               files=[{"url": f.url, "size": f.size, "hash": f.hash} for f in v.files[:40]])
        ctx.meta["name"] = it.title
        with tempfile.TemporaryDirectory(prefix="forge-library-") as tmp:
            root = Path(tmp)
            if it.type == "pack":
                service.assemble(files, root)
                return import_many(ctx, root, packs.classify([f.path for f in v.files]), {"model"}, source,
                                   params.folder or f"Library/{it.title}", packs.MAX_ITEMS)
            made, modality, kind, extra = self._one(ctx, it, files, root)
        ctx.meta.update(modality=modality, kind=kind, extra={**extra, "origin": source})
        return made

    @staticmethod
    def _one(ctx: Context, it: Any, files: dict[str, Path], root: Path) -> ingest.Made:
        ctx.progress(0.75, tr("preparing the asset"))
        first = next(iter(files.values()))
        d, args = ctx.version_dir, (ctx.project, ctx.version_dir, ctx.slug, ctx.version, it.title)
        if first.suffix.lower() != ".zip":
            if it.type == "material":
                return ingest.material({Path(n).stem: p for n, p in files.items()}, d, it.size_mm)
            if it.type == "hdri":
                return ingest.sky(first, d)
            return ingest.model(service.packed(files, next(iter(files))), *args)
        paths = _unpack(ctx, first, root, None, 0.75, 0.85)
        names = [p.relative_to(root.resolve()).as_posix() for p in paths]
        found = packs.classify(names)
        if it.type == "material" and found.materials:
            maps = next(iter(found.materials.values()))
            return ingest.material({k: root / n for k, n in maps.items()}, d)
        if it.type == "hdri" and found.hdris:
            shot = next((n for n in names if "tonemapped" in n.lower() and n.lower().endswith((".jpg", ".png"))), None)
            return ingest.sky(root / found.hdris[0], d, root / shot if shot else None)
        if it.type == "model" and found.models:
            return ingest.model(root / found.models[0], *args)
        raise ValueError(tr("nothing usable was found in the file"))


class ImportPack(Pipeline):
    id = "library.import_pack"
    title = "Import a downloaded pack"
    description = ("Opens a .zip you downloaded (Kenney, Quaternius, KayKit, OpenGameArt, Sonniss, Freesound, Fab…), recognises the "
                   "author and the license from its files and saves each model, material, sky, sound or image as an asset in a folder.")
    resources = {"cpu"}
    Params = PackParams
    accepts_input = False

    def default_slug(self, params: PackParams) -> str:
        return params.title or Path(params.file).stem

    def run(self, ctx: Context, params: PackParams) -> list[OutputFile]:
        src = Path(params.file)
        if not src.is_file():
            raise ValueError(tr("file not found: {file}", file=src.name))
        if params.license and params.license not in licenses.LICENSES:
            raise ValueError(tr("unknown license: {name}", name=params.license))
        ctx.progress(0.02, tr("reading the pack"))
        zipped = src.suffix.lower() == ".zip"
        guess, found = packs.look(src)
        title = params.title or guess.title or src.stem
        types = set(params.types) or {g["type"] for g in found.groups() if g["default"]}
        if params.match:
            found = found.matching(params.match.lower())
        if not any(g["type"] in types for g in found.groups()):
            raise ValueError(tr("nothing usable was found in the file"))
        source = ingest.origin(guess.source or "import", title, params.author or guess.author, params.license or guess.license or "unknown",
                               params.url if re.match(r"https?://", params.url) else guess.url, file=src.name)
        ctx.meta["name"] = title
        with tempfile.TemporaryDirectory(prefix="forge-library-") as tmp:
            root = Path(tmp)
            if zipped:      # a model needs its textures and buffers, wherever the pack keeps them
                _unpack(ctx, src, root, None if "model" in types else packs.files_for(found, types), 0.03, 0.3)
            else:
                shutil.copyfile(src, root / src.name)
            return import_many(ctx, root, found, types, source, params.folder or f"Library/{title}", params.limit)


def import_many(ctx: Context, root: Path, found: packs.Contents, types: set[str], source: dict[str, Any], folder: str,
                limit: int) -> list[OutputFile]:
    """Every piece becomes an asset of its own in `folder`; the asset of the job is a picture with all of them."""
    todo: list[tuple[str, str, Any]] = []
    if "model" in types:
        todo += [("model", packs.model_stem(n), root / n) for n in found.models]
    if "material" in types:
        todo += [("material", Path(k).name, {m: root / n for m, n in maps.items()}) for k, maps in found.materials.items()]
    for kind, names in (("hdri", found.hdris), ("sound", found.sounds), ("image", found.images)):
        if kind in types:
            todo += [(kind, Path(n).stem, root / n) for n in names]
    left, todo = todo[limit:], todo[:limit]
    folder = normalize_folder("/".join(re.sub(r'[<>:"|?*\\]+', " ", x) for x in folder.split("/")))
    tag = re.sub(r"[^a-z0-9]+", "-", source["title"].lower()).strip("-")[:40]
    made, failed = [], []
    try:
        for n, (kind, stem, src) in enumerate(todo):
            ctx.check_cancelled()
            ctx.progress(0.3 + 0.62 * n / len(todo), f"{stem} ({n + 1}/{len(todo)})")
            name = re.sub(r"[_\-]+", " ", stem).strip() or stem
            picture = found.previews.get(stem.lower())
            try:
                made.append(ingest.create(ctx.project, kind, src, name[:1].upper() + name[1:], {**source, "piece": stem}, folder,
                                          ["library", *([tag] if tag else [])], root / picture if picture else None))
            except Exception as e:  # noqa: BLE001 (one broken file does not lose the pack)
                failed.append(stem)
                ctx.log(f"{stem}: {type(e).__name__}: {e}")
        ctx.check_cancelled()
        if not made:
            raise ValueError(tr("none of the files could be imported; see the log"))
        _sheet(ctx.project, made).save(ctx.version_dir / "sheet.png")
    except BaseException:       # cancelled half way: the pieces go to the trash, not a half pack in the project
        for av in made:
            ctx.project.store.delete(av.slug)
        raise
    if left:
        ctx.log(tr("{n} more pieces were left out by the limit; import again with a filter to get them", n=len(left)))
    info = {"items": [av.ref for av in made], "folder": folder, "failed": failed, "left": len(left)}
    (ctx.version_dir / "pack.json").write_text(json.dumps({**info, "source": source}, indent=2, ensure_ascii=False), encoding="utf-8")
    ctx.meta.update(modality="2d", kind="image", extra={"origin": source, "pack": info})
    return [OutputFile(ctx.version_dir / "sheet.png", "primary", "image/png"),
            OutputFile(ctx.version_dir / "pack.json", "part", "application/json")]


def _sheet(project: Any, made: list[Any], cell: int = 160) -> Any:
    from PIL import Image, ImageDraw

    shown = made[:64]
    columns = min(8, len(shown))
    rows = -(-len(shown) // columns)
    sheet = Image.new("RGB", (columns * cell, rows * (cell + 18)), (24, 24, 27))
    draw = ImageDraw.Draw(sheet)
    for n, av in enumerate(shown):
        x, y = n % columns * cell, n // columns * (cell + 18)
        pv = av.preview()
        try:
            im = Image.open(project.store.file_path(av, pv)).convert("RGBA")
            im.thumbnail((cell - 12, cell - 12))
            sheet.paste(im, (x + (cell - im.width) // 2, y + (cell - im.height) // 2), im)
        except (OSError, AttributeError):       # no picture: just the name
            pass
        draw.text((x + 6, y + cell), av.name[:24].encode("latin-1", "replace").decode("latin-1"), fill=(200, 200, 205))
    return sheet


# ---------------------------------------------------------------- a material on a model

class ApplyParams(PipelineParams):
    material_asset: str = Field(description="asset with the material: one from the library, or made by 2d.material")
    tile: float = Field(1.0, gt=0, le=1000, description="size of one repetition of the texture, in the units of the model (meters)")
    resolution: Literal[512, 1024, 2048, 4096] = Field(1024, description="largest side of the textures put in the model")


class ApplyMaterial(Pipeline):
    id = "library.apply_material"
    title = "Apply a material to a model"
    description = ("Covers a model with a repeating PBR material (color, normal, roughness, ambient occlusion, metal), projected from "
                   "the six sides, without needing UVs. Good for walls, rocks, floors and props without a skeleton. No AI.")
    resources = {"cpu"}
    kind = "mesh"
    requires_input = True
    same_asset = True
    Params = ApplyParams

    def run(self, ctx: Context, params: ApplyParams) -> list[OutputFile]:
        from PIL import Image

        from forge_3d.geometry.io import load_mesh, save_mesh
        from forge_3d.geometry.render import render_view

        if ctx.input is not None and (ctx.input.modality != "3d" or ctx.input.kind == "hdri"):
            raise ValueError(tr("choose a 3D model"))
        src = ctx.input_files("primary")[0]
        if src.suffix.lower() == ".glb" and b'"skins"' in src.read_bytes()[:4_000_000]:
            raise ValueError(tr("this model has a skeleton; a repeating material would remove it"))
        av = ctx.project.store.get(params.material_asset)
        maps = {f.path.rsplit(".", 1)[0]: ctx.project.store.file_path(av, f) for f in av.files}
        if "albedo" not in maps:
            raise ValueError(tr("{ref} is not a material (it has no albedo.png)", ref=av.ref))

        images = {}
        for name, mode in (("albedo", "RGB"), ("normal", "RGB"), ("roughness", "L"), ("metallic", "L"), ("ao", "L")):
            if name in maps:
                images[name] = Image.open(maps[name]).convert(mode)
                images[name].thumbnail((params.resolution, params.resolution), Image.LANCZOS)
        mesh = project_material(load_mesh(src), images, params.tile, av.name)
        ctx.progress(0.7, tr("saving"))
        save_mesh(mesh, ctx.version_dir / "model.glb")
        render_view(mesh, 35, 22, 384).save(ctx.version_dir / "preview.png")
        ctx.meta.update(modality="3d", extra={"uses": [av.ref], "material_applied": {"asset": av.ref, "tile": params.tile}})
        return [OutputFile(ctx.version_dir / "model.glb", "primary", "model/gltf-binary"),
                OutputFile(ctx.version_dir / "preview.png", "preview", "image/png")]


def project_material(mesh: Any, maps: dict[str, Any], tile: float, name: str) -> Any:
    """Box projection: each face takes the texture from the side it looks at most. The texture never comes out mirrored,
    so the normal map stays right."""
    import numpy as np
    import trimesh
    from PIL import Image

    faces, normals = np.asarray(mesh.faces), np.asarray(mesh.face_normals)
    axis = np.abs(normals).argmax(1)
    side = axis * 2 + (normals[np.arange(len(faces)), axis] < 0)
    corners = np.stack([faces.ravel(), np.repeat(side, 3)], 1)
    keys, inverse = np.unique(corners, axis=0, return_inverse=True)
    v = np.asarray(mesh.vertices)[keys[:, 0]]
    x, y, z = v.T
    sides = np.stack([np.stack(p, 1) for p in ((-z, y), (z, y), (x, -z), (x, z), (x, y), (-x, y))])
    uv = sides[keys[:, 1], np.arange(len(v))] / tile
    size = maps["albedo"].size

    def channel(key: str, value: int) -> Any:
        return maps[key].resize(size) if key in maps else Image.new("L", size, value)

    packed = Image.merge("RGB", (channel("ao", 255), channel("roughness", 200), channel("metallic", 0)))
    pbr = trimesh.visual.material.PBRMaterial(
        name=re.sub(r"[^A-Za-z0-9_ ]+", "", name) or "material", baseColorTexture=maps["albedo"], normalTexture=maps.get("normal"),
        metallicRoughnessTexture=packed, occlusionTexture=packed, metallicFactor=1.0, roughnessFactor=1.0)
    return trimesh.Trimesh(v, inverse.reshape(-1, 3), process=False, visual=trimesh.visual.TextureVisuals(uv=uv, material=pbr))


def modality() -> Modality:
    from .exporters import EXPORTERS

    return Modality("library", "Library", [AddFromLibrary(), ImportPack(), ApplyMaterial()],
                    "Free, ready-made assets with their source and license", exporters=EXPORTERS)
