"""KayKit (Kay Lousberg): low-poly packs with one look, all CC0, from the author's public GitHub repositories.

Every pack is pinned to a commit. GitHub's file list of that commit gives the size and the hash of each file, so a
single model can be searched, checked and added without the rest of the pack. The map kits (forge_map) use the same
repositories; this source also has the packs with characters, furniture, food and space bases.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import net
from .model import Item, Provider, Query, RemoteFile, Variant, score

ORG = "KayKit-Game-Assets"
FOREVER = 10 * 365 * 86400.0            # a commit never changes


@dataclass(frozen=True)
class Pack:
    id: str
    title: str
    repo: str
    commit: str
    count: int
    tags: tuple[str, ...]
    description: str
    picture: bool = True                # the repository has a picture of the whole pack


PACKS: dict[str, Pack] = {p.id: p for p in [
    Pack("medieval", "KayKit Medieval Hexagon", "KayKit-Medieval-Hexagon-Pack-1.0", "84fa4e91af6a88989be7c99e0891cede11f2ca38", 221,
         ("medieval", "fantasy", "village", "building", "nature", "strategy"), "Medieval buildings in four team colors, trees, rocks, props and hexagon tiles.", False),
    Pack("dungeon", "KayKit Dungeon Remastered", "KayKit-Dungeon-Remastered-1.0", "b0ca9bd96a8072ab36a3a5464f00ed1e06a16d07", 203,
         ("dungeon", "fantasy", "medieval", "interior"), "Walls, floors, stairs, chests, barrels, banners, torches and furniture of a dungeon."),
    Pack("adventurers", "KayKit Adventurers", "KayKit-Character-Pack-Adventures-1.0", "672074b73ba276876a19e8816ecdc5241817ab47", 32,
         ("character", "fantasy", "medieval", "weapon", "hero"), "Rigged and animated heroes (knight, mage, barbarian, rogue) and their weapons."),
    Pack("skeletons", "KayKit Skeletons", "KayKit-Character-Pack-Skeletons-1.0", "15b62b9bad122f72926c10fb14d622c73819fa54", 17,
         ("character", "fantasy", "enemy", "undead", "weapon"), "Rigged and animated skeleton enemies and their weapons."),
    Pack("halloween", "KayKit Halloween Bits", "KayKit-Halloween-Bits-1.0", "6dc69bf6b2fa766a985754f35ec6a0324090e6c6", 63,
         ("halloween", "horror", "graveyard", "fantasy", "autumn"), "Graves, crypts, dead trees, pumpkins, fences and lanterns."),
    Pack("space", "KayKit Space Base", "KayKit-Space-Base-Bits-1.0", "6dfbcac9927d06283752c4defd4882cfe0d29666", 57,
         ("space", "sci-fi", "scifi", "base", "colony", "futuristic"), "Modules, solar panels, landing pads, vehicles and terrain of a space colony."),
    Pack("city", "KayKit City Builder", "KayKit-City-Builder-Bits-1.0", "63976910ca04d16f0fc531b9c614244be8128713", 41,
         ("city", "modern", "urban", "building", "car", "street"), "City buildings, roads, cars, street lights and street props."),
    Pack("furniture", "KayKit Furniture Bits", "KayKit-Furniture-Bits-1.0", "96d5930a8dbdb363409bbc2d3341718b00e17c9c", 53,
         ("furniture", "interior", "house", "modern", "cozy"), "Beds, sofas, tables, shelves, lamps, books and pictures."),
    Pack("restaurant", "KayKit Restaurant Bits", "KayKit-Restaurant-Bits-1.0", "153c8a7535b48237854cb54ff6890679f8c574d1", 144,
         ("restaurant", "kitchen", "food", "interior", "cooking", "cozy"), "Kitchen counters, stoves, pans, plates, ingredients and dishes."),
    Pack("prototype", "KayKit Prototype Bits", "KayKit-Prototype-Bits-1.0", "bb159596f4f5106b663741d002c8eb45c80c0f41", 72,
         ("prototype", "greybox", "primitive", "test"), "Grey-box pieces: dummies, targets, crates, barrels, walls and ramps."),
]}
_NAME = re.compile(r"^[A-Za-z0-9_\-. ()]{1,120}$")


def _stem(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return re.sub(r"(\.gltf\.glb|\.gltf|\.glb)$", "", name, flags=re.I)


class KayKit(Provider):
    id = "kaykit"
    title = "KayKit"
    home = "https://kaylousberg.itch.io"
    description = "Low-poly packs that share one look: medieval, dungeon, characters, space base, city, furniture, food."
    types = ("model", "pack")
    styles = ("lowpoly",)

    def _tree(self, pack: Pack) -> dict[str, dict[str, Any]]:
        d = net.get_json(f"https://api.github.com/repos/{ORG}/{pack.repo}/git/trees/{pack.commit}", {"recursive": "1"}, FOREVER)
        return {x["path"]: x for x in d.get("tree") or [] if x.get("type") == "blob"}

    @staticmethod
    def _models(tree: dict[str, dict[str, Any]]) -> dict[str, str]:
        """{name: path} of the glTF models (the packs repeat them as FBX and OBJ)."""
        out: dict[str, str] = {}
        for path in sorted(tree):
            if path.lower().endswith((".gltf", ".glb")) and _NAME.match(_stem(path)):
                out.setdefault(_stem(path), path)
        return out

    def _remote(self, pack: Pack, tree: dict[str, dict[str, Any]], path: str, dest: str) -> RemoteFile:
        from urllib.parse import quote

        return RemoteFile(f"https://raw.githubusercontent.com/{ORG}/{pack.repo}/{pack.commit}/{quote(path)}", dest,
                          int(tree[path]["size"]), f"gitblob:{tree[path]['sha']}")

    def _pack_item(self, p: Pack) -> Item:
        return Item(f"{self.id}:{p.id}", "pack", p.title, "Kay Lousberg", "cc0", f"https://github.com/{ORG}/{p.repo}",
                    "lowpoly", list(p.tags), p.description, p.id, has_thumb=p.picture, pack_picture=True, count=p.count)

    def _model_item(self, p: Pack, name: str) -> Item:
        words = re.sub(r"[_\-]+", " ", name).strip()
        return Item(f"{self.id}:{p.id}/{name}", "model", words[:1].upper() + words[1:], "Kay Lousberg", "cc0",
                    f"https://github.com/{ORG}/{p.repo}", "lowpoly", [*words.lower().split(), *p.tags], "", p.id,
                    has_thumb=p.picture, pack_picture=True, previewable=True)

    def search(self, q: Query) -> tuple[list[Item], int]:
        if q.group and q.group not in PACKS:
            return [], 0
        packs = [PACKS[q.group]] if q.group else list(PACKS.values())
        if q.ids:
            packs = [p for p in packs if any(i.split("/")[0] == p.id for i in q.ids)]
        words = q.text.lower().replace("-", " ").split()
        rows: list[tuple[float, Item]] = []
        failed: net.LibraryError | None = None
        for p in packs:
            item = self._pack_item(p)
            s = score(words, p.title, p.tags) if words else 1.0
            if q.type in ("", "pack") and s and (not q.ids or p.id in q.ids):
                rows.append((s + 100, item))
            if q.type not in ("", "model") or (not words and not q.group and not q.ids and q.type != "model"):
                continue
            try:
                names = self._models(self._tree(p))
            except net.LibraryError as e:
                failed = e
                continue
            for name in names:
                m = self._model_item(p, name)
                s = score(words, m.title, m.tags) if words else 1.0
                if s and (not q.ids or f"{p.id}/{name}" in q.ids or p.id in q.ids):
                    rows.append((s, m))
        if failed and not rows:
            raise failed
        rows.sort(key=lambda r: -r[0])
        return [i for _, i in rows[q.offset:q.offset + q.limit]], len(rows)

    def item(self, key: str) -> Item:
        pid, _, name = key.partition("/")
        pack = PACKS[pid]
        tree = self._tree(pack)
        if not name:
            it = self._pack_item(pack)
            files: dict[str, RemoteFile] = {}
            for path in self._models(tree).values():
                for f in self._files(pack, tree, path, path):
                    files.setdefault(f.path, f)
            it.variants = [Variant("all", "GLTF", tuple(files.values()))]
        else:
            path = self._models(tree)[name]
            it = self._model_item(pack, name)
            it.variants = [Variant("gltf", "GLTF", tuple(self._files(pack, tree, path, path.rsplit("/", 1)[-1])))]
        it.default_variant = it.variants[0].id
        return it

    def _files(self, pack: Pack, tree: dict[str, dict[str, Any]], path: str, dest: str) -> list[RemoteFile]:
        """The model and what sits next to it with the same name (.bin) or is the texture of the folder (.png)."""
        out = [self._remote(pack, tree, path, dest)]
        if path.lower().endswith(".gltf"):
            here, there = path.rsplit("/", 1)[0], dest.rpartition("/")[0]
            for other in tree:
                if other.rsplit("/", 1)[0] == here and (other == path[:-5] + ".bin" or other.lower().endswith(".png")):
                    out.append(self._remote(pack, tree, other, f"{there}/{other.rsplit('/', 1)[-1]}".lstrip("/")))
        return out

    def thumb_url(self, key: str) -> str | None:
        pack = PACKS[key.partition("/")[0]]
        tree = self._tree(pack)
        shots = [p for p in tree if p.lower().endswith(".png") and "extra" not in p.lower() and "source" not in p.lower()
                 and ("sample" in p.lower() or p.lower().endswith("contents.png"))]
        shots = [p for p in shots if tree[p]["size"] < net.MAX_THUMB]
        # the picture with everything in the pack says the most; otherwise the lightest sample
        best = next((p for p in shots if p.lower().endswith("contents.png")), None) or min(shots, key=lambda p: tree[p]["size"], default=None)
        return self._remote(pack, tree, best, "x.png").url if best else None

    def groups(self) -> list[dict[str, Any]]:
        return [{"id": p.id, "title": p.title, "count": p.count, "description": p.description} for p in PACKS.values()]
