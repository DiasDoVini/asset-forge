"""ambientCG: PBR materials, HDRIs and a few scanned models, all CC0, through its public API (v3).

No key, no published rate limit; one person runs the site, so answers are cached and only what the user adds is
downloaded. The source publishes sizes but no hashes.
"""
from __future__ import annotations

import re
from typing import Any

from . import net
from .model import Item, Provider, Query, RemoteFile, Variant

API = "https://ambientcg.com/api/v3/assets"
MEDIA = "https://acg-media.struffelproductions.com/file/ambientCG-Web/media/thumbnail/256-PNG"
KINDS = {"material": "material", "hdri": "hdri", "model": "3d-model"}
TYPE_OF = {v: k for k, v in KINDS.items()}
_ID = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")
_BIG = re.compile(r"(?:^|-)(12|16|24|32)K")


class AmbientCG(Provider):
    id = "ambientcg"
    title = "ambientCG"
    home = "https://ambientcg.com"
    description = "More than two thousand PBR materials (ground, walls, metal, fabric) and skies (HDRI)."
    types = ("material", "hdri", "model")
    styles = ("realistic",)

    def _item(self, d: dict[str, Any]) -> Item | None:
        key, kind = str(d.get("id") or ""), TYPE_OF.get(str(d.get("type")))
        if not _ID.match(key) or not kind:
            return None
        tags = [str(t) for t in d.get("prettyTags") or d.get("tags") or [] if not str(t).isdigit()]
        return Item(f"{self.id}:{key}", kind, str(d.get("title") or key), self.title, "cc0", f"{self.home}/a/{key}",
                    "realistic", tags[:24])

    def _ask(self, max_age: float = 24 * 3600, **params: Any) -> dict[str, Any]:
        return net.get_json(API, {"include": "title,type,tags", **params}, max_age)

    def search(self, q: Query) -> tuple[list[Item], int]:
        if q.group or (q.type and q.type not in KINDS):
            return [], 0
        params: dict[str, Any] = {"type": KINDS.get(q.type) or ",".join(KINDS.values()), "sort": "popular",
                                  "limit": q.limit, "offset": q.offset}
        if q.ids:
            params["id"] = ",".join(q.ids)
        if q.text:
            params["q"] = " ".join(q.text.split()[:6])
        d = self._ask(**params)
        return [i for a in d.get("assets") or [] if (i := self._item(a))], int(d.get("totalResults") or 0)

    def item(self, key: str) -> Item:
        if not _ID.match(key):
            raise KeyError(key)
        d = next((a for a in self._ask(7 * 86400, id=key, include="title,type,tags,downloads").get("assets") or []
                  if a.get("id") == key), None)
        it = self._item(d) if d else None
        if it is None:
            raise KeyError(key)
        for f in d.get("downloads") or []:
            vid = str(f.get("attributes") or "")
            if f.get("extension") == "zip" and vid and not _BIG.search(vid):
                it.variants.append(Variant(vid, vid.replace("-", " "),
                                           (RemoteFile(f["url"], f"{key}.zip", int(f.get("size") or 0)),)))
        ids = [v.id for v in it.variants]
        it.default_variant = next((v for v in ("2K-JPG", "2K", "LQ-1K-JPG", "1K-JPG") if v in ids), ids[0] if ids else "")
        return it

    def thumb_url(self, key: str) -> str | None:
        return f"{MEDIA}/{key}.png" if _ID.match(key) else None
