"""What every source of the library answers with."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

from . import licenses

TYPES = ("model", "material", "hdri", "sound", "image", "pack")
STYLES = ("lowpoly", "realistic", "pixel", "other")


@dataclass(frozen=True)
class RemoteFile:
    url: str
    path: str                       # where it goes, relative to the item's folder
    size: int = 0                   # 0 = the source does not say
    hash: str = ""                  # "md5:…", "sha256:…" or "gitblob:…" when the source publishes one


@dataclass(frozen=True)
class Variant:
    id: str                         # "2k", "1K-JPG"
    label: str
    files: tuple[RemoteFile, ...] = ()

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


@dataclass
class Item:
    id: str                         # "<provider>:<id in the source>"
    type: str
    title: str
    author: str
    license: str                    # id in licenses.py
    url: str                        # page a person can open
    style: str = "other"
    tags: list[str] = field(default_factory=list)
    description: str = ""
    group: str = ""                 # pack the item belongs to
    has_thumb: bool = True
    pack_picture: bool = False      # the picture shows the whole pack, not this item
    previewable: bool = False       # a small 3D preview can be loaded on request
    count: int = 0                  # items inside a pack
    size_mm: list[float] = field(default_factory=list)
    polygons: int = 0
    variants: list[Variant] = field(default_factory=list)
    default_variant: str = ""

    @property
    def provider(self) -> str:
        return self.id.split(":", 1)[0]

    @property
    def key(self) -> str:
        return self.id.split(":", 1)[1]

    def variant(self, vid: str | None = None) -> Variant:
        if not self.variants:
            raise ValueError(self.id)
        wanted = vid or self.default_variant
        found = next((v for v in self.variants if v.id.lower() == wanted.lower()), None)
        if found is None and vid:
            from ..i18n import tr

            raise ValueError(tr("{item} has no version {variant}. Available: {options}", item=self.id, variant=vid,
                                options=", ".join(v.id for v in self.variants)))
        return found or self.variants[0]

    def summary(self) -> dict[str, Any]:
        d = {k: v for k, v in asdict(self).items() if k not in ("variants", "default_variant")}
        return {**d, "provider": self.provider, "license": licenses.get(self.license).describe(),
                "thumb": f"/api/library/thumb/{self.id}" if self.has_thumb else None}

    def detail(self) -> dict[str, Any]:
        return {**self.summary(), "default_variant": self.default_variant,
                "variants": [{"id": v.id, "label": v.label, "size": v.size, "files": len(v.files)} for v in self.variants]}


@dataclass
class Query:
    text: str = ""
    type: str = ""
    style: str = ""
    group: str = ""                 # pack or collection of one source
    ids: tuple[str, ...] = ()       # only these items (curated collections)
    offset: int = 0
    limit: int = 40


class Provider:
    """One source with an official, allowed way to search and download."""

    id = ""
    title = ""
    home = ""
    description = ""
    license = "cc0"
    credit = ""                     # shown next to what comes from it, when its terms ask for that
    types: tuple[str, ...] = ()
    styles: tuple[str, ...] = ()

    def search(self, q: Query) -> tuple[list[Item], int]:
        """(the page of items, how many there are in total)."""
        raise NotImplementedError

    def item(self, key: str) -> Item:
        """Details with the variants. KeyError when it does not exist."""
        raise NotImplementedError

    def thumb_url(self, key: str) -> str | None:
        raise NotImplementedError

    def groups(self) -> list[dict[str, Any]]:
        """Packs or collections to browse by. Never contacts the source."""
        return []

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "home": self.home, "description": self.description,
                "license": licenses.get(self.license).describe(), "credit": self.credit, "types": list(self.types),
                "styles": list(self.styles), "groups": self.groups()}


def score(words: Iterable[str], title: str, tags: Iterable[str], text: str = "") -> float:
    """How well an item answers the words: 0 when any of them is missing."""
    title, tagset, text = title.lower(), {t.lower() for t in tags}, text.lower()
    total = 0.0
    for w in words:
        if w in title.split():
            total += 4
        elif w in tagset:
            total += 3
        elif w in title:
            total += 2
        elif any(w in t for t in tagset):
            total += 1.5
        elif w in text:
            total += 0.5
        else:
            return 0.0
    return total
