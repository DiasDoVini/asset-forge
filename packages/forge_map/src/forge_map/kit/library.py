"""Model kits: ready 3D models a map can use from the start, before anything is generated for it.

Every kit lives in a library project of its own next to the user's projects, so its models are ordinary assets: the
picker shows them, maps refer to them as `project:slug`, and the engine exporters, previews and levels of detail need
nothing special. The starter kit is built by the tool (models.py); the packs are downloaded when the user asks, from
the public repositories of their author, and record where they came from and under which license.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Callable

import numpy as np

from forge_core.i18n import tr

from ..doc import MapDoc, ScatterItem
from ..kinds import kind
from . import models

if TYPE_CHECKING:
    from forge_core.project import Project

MANIFEST = "kit.json"
SKIN_OF_THEME = {"frozen_north": "snow", "gothic_victorian": "dark", "arid_desert": "dry"}
MAX_UNPACKED = 1 << 30                      # a pack unpacks to far less; anything larger is not what we expect
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


@dataclass(frozen=True)
class Kit:
    id: str
    title: str
    description: str
    project: str                            # slug of the library project
    license: str
    license_url: str
    author: str
    source: str
    use: dict[str, tuple[str, ...]]         # kind -> models that stand for it ("kind:0" = first team, "kind:1" = second)
    repo: str = ""                          # GitHub repository and pinned commit of a pack; empty = built by the tool
    commit: str = ""
    size: int = 0                           # approximate bytes of the download
    meters: float = 1.0                     # meters per unit, for the models no kind gives a size to
    skip: tuple[str, ...] = ()              # prefixes of files that make no sense on a free terrain

    @property
    def is_pack(self) -> bool:
        return bool(self.repo)

    @property
    def url(self) -> str:
        return f"https://codeload.github.com/{self.repo}/zip/{self.commit}" if self.repo else ""


def _starter_use() -> dict[str, tuple[str, ...]]:
    use: dict[str, list[str]] = {}
    for name, (k, _, _) in models.MODELS.items():
        if name not in ("tree-palm", "cactus", "training-dummy"):
            use.setdefault(k, []).append(name)
    for name in models.TEAM_MODELS:
        if name != "buggy":
            k = models.MODELS[name][0]
            use[f"{k}:0"], use[f"{k}:1"] = [f"{name}--blue"], [f"{name}--red"]
    use["vehicle"] = ["buggy--blue", "buggy--red", "buggy"]
    return {k: tuple(v) for k, v in use.items()}


CC0 = ("CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/")


def _kaykit(kid: str, title: str, description: str, repo: str, commit: str, size: int, meters: float,
            use: dict[str, tuple[str, ...]], skip: tuple[str, ...] = ()) -> Kit:
    return Kit(f"kaykit-{kid}", title, description, f"map-kit-kaykit-{kid}", *CC0, "Kay Lousberg",
               f"https://github.com/KayKit-Game-Assets/{repo}", use, f"KayKit-Game-Assets/{repo}", commit, size, meters, skip)


KITS: dict[str, Kit] = {k.id: k for k in [
    Kit("starter", "Asset Forge starter kit", "Low-poly trees, rocks, houses, crates, towers, creatures and mannequins "
        "built by the tool itself, in meters, with snow, dark and dry versions. Ready right away.", "map-kit-starter",
        *CC0, "Asset Forge", "", _starter_use()),
    _kaykit("medieval", "KayKit Medieval Hexagon", "Medieval buildings in four team colors, towers, castles, trees, "
            "rocks and props.", "KayKit-Medieval-Hexagon-Pack-1.0", "84fa4e91af6a88989be7c99e0891cede11f2ca38",
            65_400_000, 6.0, {
                "tree": ("tree_single_A", "tree_single_B"), "bush": ("waterplant_A", "waterplant_B"),
                "rock": ("rock_single_A", "rock_single_C", "rock_single_E"), "cliff": ("rock_single_B", "rock_single_D"),
                "crate": ("crate_A_big", "crate_B_big", "barrel"), "loot": ("crate_open",),
                "supply_drop": ("crate_long_A",), "camp": ("tent",), "dummy": ("target",),
                "building": ("building_home_A_green", "building_home_B_green", "building_tavern_green",
                             "building_blacksmith_green"),
                "tower:0": ("building_tower_A_blue",), "tower:1": ("building_tower_A_red",),
                "inhibitor:0": ("building_barracks_blue",), "inhibitor:1": ("building_barracks_red",),
                "core:0": ("building_castle_blue",), "core:1": ("building_castle_red",),
                "shop:0": ("building_market_blue",), "shop:1": ("building_market_red",)}, ("hex_", "cloud_")),
    _kaykit("dungeon", "KayKit Dungeon", "Barrels, crates, chests, columns, banners, torches and walls.",
            "KayKit-Dungeon-Remastered-1.0", "b0ca9bd96a8072ab36a3a5464f00ed1e06a16d07", 44_900_000, 1.0, {
                "crate": ("barrel_large", "crates_stacked", "box_large"), "loot": ("chest", "chest_gold"),
                "ruin": ("wall_broken", "pillar_decorated"), "brazier": ("torch_lit",)}),
    _kaykit("city", "KayKit City Builder", "City buildings, cars, street lights and street props.",
            "KayKit-City-Builder-Bits-1.0", "63976910ca04d16f0fc531b9c614244be8128713", 10_000_000, 5.0, {
                "building": tuple(f"building_{c}_withoutBase" for c in "ABCDEFGH"), "lamp": ("streetlight",),
                "vehicle": ("car_sedan", "car_hatchback", "car_taxi", "car_police"),
                "crate": ("box_A", "box_B", "dumpster"), "bush": ("bush",)}, ("road_", "base")),
    _kaykit("halloween", "KayKit Halloween", "Graves, crypts, dead trees, autumn pines, fences and lanterns.",
            "KayKit-Halloween-Bits-1.0", "6dc69bf6b2fa766a985754f35ec6a0324090e6c6", 10_300_000, 1.0, {
                "grave": ("grave_A", "grave_B", "gravestone"), "lamp": ("lantern_standing",), "fence": ("fence",),
                "ruin": ("crypt", "arch"), "statue": ("shrine",)}),
    _kaykit("prototype", "KayKit Prototype", "Grey-box pieces: dummies, targets, crates, barrels, walls, ramps and "
            "primitives.", "KayKit-Prototype-Bits-1.0", "bb159596f4f5106b663741d002c8eb45c80c0f41", 9_300_000, 1.0, {
                "crate": ("Box_A", "Box_B", "Barrel_A", "Barrel_B"), "dummy": ("Dummy_Base",),
                "prop": ("Primitive_Cube",), "artifact": ("Coin_A",)}),
]}


def _lock(name: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(name, threading.Lock())


def slug_of(model: str) -> str:
    from forge_core.project import slugify

    return slugify(model.replace("--", "-").replace("_", "-"))


def library(kit: Kit, projects_dir: Path, create: bool = False) -> "Project | None":
    from forge_core.project import Project

    root = Path(projects_dir) / kit.project
    if (root / "project.yaml").exists():
        return Project.load(root)
    if not create:
        return None
    text = tr("Models for maps: {title}. Author: {author}. License: {license} ({url}).", title=kit.title,
              author=kit.author, license=kit.license, url=kit.license_url)
    return Project.create(root, name=kit.title, description=text)


def installed(kit: Kit, projects_dir: Path) -> bool:
    return not kit.is_pack or (Path(projects_dir) / kit.project / MANIFEST).exists()


def describe(projects_dir: Path) -> list[dict[str, Any]]:
    return [{"id": k.id, "title": k.title, "description": k.description, "project": k.project, "license": k.license,
             "license_url": k.license_url, "author": k.author, "source": k.source, "size": k.size, "pack": k.is_pack,
             "installed": installed(k, projects_dir), "kinds": sorted({u.split(":")[0] for u in k.use})}
            for k in KITS.values()]


# ---------------------------------------------------------------- writing models into the library

def _pictures(mesh, folder: Path) -> list[tuple[Path, str]]:
    """preview.png (three-quarter view) and top.png (from straight above, transparent, for the 2D map). Without
    forge_3d the models still work, they only have no pictures."""
    try:
        from forge_3d.geometry.render import render_top, render_view
    except ImportError:
        return []
    out = [(folder / "preview.png", "preview"), (folder / "top.png", "part")]
    render_view(mesh, 35, 22, 320).save(out[0][0])
    render_top(mesh, 192).save(out[1][0])
    return out


def _store(project: "Project", kit: Kit, slug: str, title: str, scene, folder: str, model: str) -> None:
    store = project.store
    n, d = store.reserve_version(slug)
    try:
        path = d / "model.glb"
        path.write_bytes(scene.export(file_type="glb"))
        mesh = scene if hasattr(scene, "vertices") else scene.to_geometry()
        files = [(path, "primary", "model/gltf-binary"), *((p, role, None) for p, role in _pictures(mesh, d))]
        store.finalize(slug, n, files, modality="3d", kind="mesh", name=title, tags=["map-kit", kit.id],
                       pipeline="core.import",
                       extra={"kit": {"id": kit.id, "model": model, "license": kit.license,
                                      "license_url": kit.license_url, "author": kit.author, "source": kit.source},
                              "size_m": [round(float(v), 3) for v in mesh.extents],
                              "top_radius": round(float(np.abs(mesh.vertices[:, [0, 2]]).max()), 3)})
        store.set_meta(slug, folder=folder, category="environment")
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise


def ensure(kit: Kit, projects_dir: Path, wanted: list[str] | None = None) -> dict[str, str]:
    """{model: reference} of the models a map wants. The starter kit builds what is missing (`wanted` empty = all of
    it); a pack only has what was installed."""
    projects_dir = Path(projects_dir)
    if kit.is_pack:
        p = library(kit, projects_dir)
        try:
            names = json.loads((projects_dir / kit.project / MANIFEST).read_text(encoding="utf-8"))["models"]
        except (OSError, ValueError, KeyError):
            return {}
        have = set(p.store.slugs()) if p else set()
        return {m: f"{kit.project}:{s}" for m, s in names.items() if s in have and (wanted is None or m in wanted)}
    out = {}
    with _lock(kit.project):
        p = library(kit, projects_dir, create=True)
        have = set(p.store.slugs())
        for m in wanted if wanted is not None else models.all_names():
            slug = slug_of(m)
            if slug not in have:
                base, _, skin = m.partition("--")
                k, title, _ = models.MODELS[base]
                _store(p, kit, slug, title + (f" ({skin})" if skin else ""), models.build_model(m),
                       kind(k).category.capitalize(), m)
            out[m] = f"{kit.project}:{slug}"
    return out


# ---------------------------------------------------------------- packs

def _sizes(kit: Kit) -> dict[str, tuple[float, float]]:
    """model -> (height, footprint width) in meters, from the kind it stands for."""
    return {m: (kind(u.split(":")[0]).height, kind(u.split(":")[0]).radius * 2) for u, ms in kit.use.items() for m in ms}


def _to_meters(scene, kit: Kit, size: tuple[float, float] | None):
    """The model standing on the ground at the origin, as large as its kind (the smaller fit of height and width)."""
    ex = np.maximum(np.asarray(scene.extents, float), 1e-6)
    k = min(size[0] / ex[1], size[1] / max(ex[0], ex[2])) if size else kit.meters
    m = np.eye(4)
    m[:3, :3] *= k
    lo, hi = scene.bounds
    m[:3, 3] = [-(lo[0] + hi[0]) / 2 * k, -lo[1] * k, -(lo[2] + hi[2]) / 2 * k]
    scene.apply_transform(m)
    return scene


def _safe_members(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    out, total = [], 0
    for i in z.infolist():
        p = PurePosixPath(i.filename)
        if i.is_dir() or p.is_absolute() or ".." in p.parts or ":" in i.filename or "\\" in i.filename:
            continue
        if p.suffix.lower() in (".gltf", ".glb", ".bin", ".png") or p.name.lower().startswith("license"):
            total += i.file_size
            if total > MAX_UNPACKED:
                raise ValueError(tr("the pack is larger than expected"))
            out.append(i)
    return out


def install_zip(kit: Kit, archive: Path, projects_dir: Path, on: Callable[[float, str], None] | None = None,
                cancelled: Callable[[], bool] = lambda: False) -> int:
    """Puts the models of a downloaded pack into its library project; returns how many. Running it again only adds
    what is missing."""
    import trimesh

    projects_dir = Path(projects_dir)
    sizes = _sizes(kit)
    with _lock(kit.project), tempfile.TemporaryDirectory(prefix="forge-kit-") as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(archive) as z:
            for i in _safe_members(z):
                z.extract(i, root)
        found: dict[str, Path] = {}
        for f in sorted(root.rglob("*")):
            name = f.name[:-len(".gltf.glb")] if f.name.lower().endswith(".gltf.glb") else f.stem
            if f.suffix.lower() in (".gltf", ".glb") and not (kit.skip and name.startswith(kit.skip)):
                found.setdefault(name, f)
        if not found:
            raise ValueError(tr("no 3D models in the pack"))
        project = library(kit, projects_dir, create=True)
        have = set(project.store.slugs())
        names: dict[str, str] = {}
        failed: list[str] = []
        for n, (name, f) in enumerate(found.items()):
            if cancelled():
                raise InterruptedError
            slug = slug_of(name)
            if slug not in have:
                try:
                    scene = _to_meters(trimesh.load(f, force="scene"), kit, sizes.get(name))
                    _store(project, kit, slug, name.replace("_", " "), scene, "Models", name)
                except Exception as e:  # noqa: BLE001 (one broken file must not lose the pack)
                    failed.append(f"{name}: {e}")
                    continue
            names[name] = slug
            if on:
                on((n + 1) / len(found), name)
        if not names:
            raise ValueError(tr("none of the models could be read: {error}", error=failed[0] if failed else ""))
        for f in root.rglob("*"):
            if f.is_file() and f.name.lower().startswith("license"):
                shutil.copyfile(f, project.root / "LICENSE.txt")
                break
        data = {"kit": kit.id, "repo": kit.repo, "commit": kit.commit, "license": kit.license, "source": kit.source,
                "models": names, "failed": failed}
        part = project.root / (MANIFEST + ".tmp")
        part.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(part, project.root / MANIFEST)
    return len(names)


# ---------------------------------------------------------------- using a kit in a map

def _pick(kit: Kit, k: str, team: int | None) -> tuple[str, ...]:
    if team is not None and (own := kit.use.get(f"{k}:{min(team, 1)}")):
        return own
    return kit.use.get(k) or kit.use.get(f"{k}:0") or ()


def _for_theme(names: tuple[str, ...], k: str, theme: str | None) -> tuple[str, ...]:
    """The starter models that suit a theme."""
    skin = SKIN_OF_THEME.get(theme or "", "")
    if k == "tree" and skin == "dry":
        return ("tree-palm", "cactus", "tree-slim--dry")
    if k == "tree" and skin == "snow":
        return ("tree-pine--snow", "tree-pine", "tree-slim--snow")
    return tuple(f"{n}--{skin}" if skin and n in models.NATURE else n for n in names)


def apply(doc: MapDoc, kit_id: str, projects_dir: Path, overwrite: bool = False) -> tuple[MapDoc, int]:
    """The document with the models of a kit on every object and scatter item that has none (`overwrite`: on all of
    them). Kinds the kit does not have come from the starter kit. Returns (doc, how many got a model)."""
    kit = KITS.get(kit_id)
    if kit is None:
        raise ValueError(tr("unknown model kit: {kit} (use {kits})", kit=kit_id, kits=", ".join(KITS)))
    if not installed(kit, projects_dir):
        raise ValueError(tr("the kit {title} is not installed yet: install it in Setup, under Map models",
                            title=kit.title))
    d = doc.model_copy(deep=True)
    teams = {t.id: i for i, t in enumerate(d.teams)}
    packed = ensure(kit, projects_dir) if kit.is_pack else {}
    need: set[str] = set()

    def choices(k: str, team: str | None) -> list[str]:
        """Models for a kind: references when they come from the pack, names of starter models otherwise."""
        i = teams.get(team) if team else None
        own = [packed[n] for n in _pick(kit, k, i) if n in packed]
        if own:
            return own
        names = _for_theme(_pick(KITS["starter"], k, i), k, d.theme_preset)
        need.update(names)
        return list(names)

    # what is needed first, so that only those models are built
    objects = [(o, choices(o.kind, o.team)) for o in d.objects if overwrite or not o.asset]
    items = [(s, it, choices(it.kind, None)) for s in d.scatter for it in s.items if overwrite or not it.asset]
    refs = ensure(KITS["starter"], projects_dir, sorted(need)) if need else {}
    count = 0
    for o, names in objects:
        if names:
            n = names[zlib.crc32(o.id.encode()) % len(names)]
            o.asset = refs.get(n, n)
            count += 1
    for s, it, names in items:
        if not names:
            continue
        at = next(i for i, x in enumerate(s.items) if x is it)
        s.items[at:at + 1] = [ScatterItem(**{**it.model_dump(), "asset": refs.get(n, n), "weight": it.weight / len(names)})
                              for n in names]
        count += 1
    d.meta["kit"] = kit.id
    return d, count
