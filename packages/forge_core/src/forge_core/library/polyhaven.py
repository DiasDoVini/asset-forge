"""Poly Haven: photo-real models, PBR textures and HDRIs, all CC0, through its public API.

Terms (github.com/Poly-Haven/Public-API, ToS.md): free for any use, commercial too, without a key; every request carries
the name of the program (net.USER_AGENT) and the program tells the user where the content comes from (`credit`).
"""
from __future__ import annotations

import re
from typing import Any

from . import net
from .model import Item, Provider, Query, RemoteFile, Variant, score

API = "https://api.polyhaven.com"
KINDS = {"model": "models", "material": "textures", "hdri": "hdris"}
TYPE_OF = {2: "model", 1: "material", 0: "hdri"}
RESOLUTIONS = ("1k", "2k", "4k", "8k")
COLLECTIONS = {"verdant_trail": "Verdant Trail (forest path)", "pine_forest": "Pine Forest", "namaqualand": "Namaqualand (rocky desert)",
               "smugglers_cove": "Smugglers Cove (pirates, pier)", "the_shed": "The Shed (old workshop)",
               "hidden_alley": "Hidden Alley (old street)", "project_lighthouse": "Project Lighthouse (coast)", "moon": "Moon"}
_ID = re.compile(r"^[A-Za-z0-9_\-]{1,100}$")
# map of a texture set -> names Poly Haven gives it
MAPS = {"albedo": ("Diffuse", "diffuse", "diff", "col_01", "coll1", "col1"), "normal": ("nor_gl",), "roughness": ("Rough", "rough"),
        "ao": ("AO", "ao"), "height": ("Displacement", "disp"), "metallic": ("Metal", "metal", "metallic")}


class PolyHaven(Provider):
    id = "polyhaven"
    title = "Poly Haven"
    home = "https://polyhaven.com"
    description = "Photo-real 3D models, PBR materials and skies (HDRI), from 1K to 8K."
    credit = "Powered by Poly Haven"
    types = ("model", "material", "hdri")
    styles = ("realistic",)

    def _list(self, kind: str) -> dict[str, dict[str, Any]]:
        d = net.get_json(f"{API}/assets", {"type": KINDS[kind]})
        return {k: v for k, v in d.items() if _ID.match(k)} if isinstance(d, dict) else {}

    def _item(self, key: str, d: dict[str, Any], kind: str) -> Item:
        cats = [c for c in d.get("categories") or [] if not c.startswith("collection:")]
        group = next((c.split(":", 1)[1].strip() for c in d.get("categories") or [] if c.startswith("collection:")), "")
        dims = d.get("dimensions") if kind != "hdri" else None
        return Item(f"{self.id}:{key}", kind, str(d.get("name") or key).replace("_", " "),
                    ", ".join(d.get("authors") or {}) or self.title, "cc0", f"{self.home}/a/{key}", "realistic",
                    [*cats, *(d.get("tags") or [])][:24], str(d.get("description") or "")[:600], group,
                    previewable=kind == "model", polygons=int(d.get("polycount") or 0),
                    size_mm=[round(float(x), 1) for x in dims or [] if isinstance(x, (int, float))])

    def search(self, q: Query) -> tuple[list[Item], int]:
        rows: list[tuple[float, str, dict[str, Any], str]] = []
        for kind in KINDS if not q.type else [q.type] if q.type in KINDS else []:
            items = self._list(kind)
            items = {k: v for k, v in items.items() if (not q.ids or k in q.ids)
                     and (not q.group or f"collection: {q.group}" in (v.get("categories") or []))}
            if not items:
                continue
            if q.text:
                rows += self._ranked(q.text, kind, items)
            else:
                rows += [(float(v.get("download_count") or 0), k, v, kind) for k, v in items.items()]
        rows.sort(key=lambda r: -r[0])
        return [self._item(k, v, kind) for _, k, v, kind in rows[q.offset:q.offset + q.limit]], len(rows)

    def _ranked(self, text: str, kind: str, items: dict[str, dict[str, Any]]) -> list[tuple[float, str, dict[str, Any], str]]:
        """Its own search understands other languages and synonyms; when it does not answer, the words decide."""
        words = text.lower().split()

        def literal(d: dict[str, Any]) -> float:
            return score(words, str(d.get("name")).replace("_", " "), d.get("tags") or [], str(d.get("description")))

        try:
            found = net.get_json(f"{API}/search", {"q": text.lower()[:100], "t": KINDS[kind], "min": "0.45"}, 7 * 86400)
            # the scores compare across the three lists; what has the words comes before what only means something close
            return [(float(r["score"]) + min(4.0, literal(items[r["slug"]])) / 8, r["slug"], items[r["slug"]], kind)
                    for r in found["results"] if r.get("slug") in items]
        except (net.LibraryError, KeyError, TypeError):
            return [(s, k, v, kind) for k, v in items.items() if (s := literal(v))]

    def _find(self, key: str) -> tuple[dict[str, Any], str]:
        if not _ID.match(key):
            raise KeyError(key)
        for kind in KINDS:
            if d := self._list(kind).get(key):
                return d, kind
        raise KeyError(key)

    def item(self, key: str) -> Item:
        d, kind = self._find(key)
        it = self._item(key, d, kind)
        files = net.get_json(f"{API}/files/{key}", max_age=7 * 86400)
        it.variants = [v for r in RESOLUTIONS if (v := getattr(self, f"_{kind}")(files, r))]
        ids = [v.id for v in it.variants]
        it.default_variant = next((r for r in ("2k" if kind != "model" else "1k", "1k") if r in ids), ids[0] if ids else "")
        return it

    @staticmethod
    def _remote(f: dict[str, Any], path: str) -> RemoteFile:
        return RemoteFile(f["url"], path, int(f.get("size") or 0), f"md5:{f['md5']}" if f.get("md5") else "")

    def _model(self, files: dict[str, Any], r: str) -> Variant | None:
        g = ((files.get("gltf") or {}).get(r) or {}).get("gltf")
        if not g:
            return None
        out = [self._remote(g, "model.gltf"), *(self._remote(f, p) for p, f in (g.get("include") or {}).items())]
        return Variant(r, r.upper(), tuple(out))

    def _material(self, files: dict[str, Any], r: str) -> Variant | None:
        out = []
        for name, keys in MAPS.items():
            by = next((files[k][r] for k in keys if r in (files.get(k) or {})), None)
            f = by and (by.get("jpg") or by.get("png"))
            if f:
                out.append(self._remote(f, name + ("." + f["url"].rsplit(".", 1)[-1].lower())))
        return Variant(r, r.upper(), tuple(out)) if out and out[0].path.startswith("albedo") else None

    def _hdri(self, files: dict[str, Any], r: str) -> Variant | None:
        by = (files.get("hdri") or {}).get(r) or {}
        ext = "hdr" if by.get("hdr") else "exr"
        return Variant(r, r.upper(), (self._remote(by[ext], f"sky.{ext}"),)) if by.get(ext) else None

    def thumb_url(self, key: str) -> str | None:
        return self._find(key)[0].get("thumbnail_url")

    def groups(self) -> list[dict[str, Any]]:
        return [{"id": k, "title": t} for k, t in COLLECTIONS.items()]
