"""Ready outlines: countries and states from Natural Earth (public domain), downloaded only when the user asks for it in
Setup. Until then the catalog is empty, and a picture or an SVG does the same job (trace.py)."""
from __future__ import annotations

import functools
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from forge_core.i18n import language, tr

from .outline import ring_area
from .trace import Traced, from_geometry

COMMIT = "9380cca83db5f9aef52d5e762765100745f84b27"           # v5.1.1
SOURCE = "https://github.com/nvkelso/natural-earth-vector"
LICENSE = "Public domain (Natural Earth)"
LICENSE_URL = "https://www.naturalearthdata.com/about/terms-of-use/"


@dataclass(frozen=True)
class DataFile:
    name: str
    size: int                      # bytes
    blob: str                      # git hash of the content

    @property
    def url(self) -> str:
        return f"https://raw.githubusercontent.com/nvkelso/natural-earth-vector/{COMMIT}/geojson/{self.name}"

    def check(self, path: Path) -> bool:
        data = path.read_bytes()
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == self.blob


FILES = (DataFile("ne_50m_admin_0_countries.geojson", 3083490, "9d99f26dc470fcdbd08b062c813005acbdf73ccb"),
         DataFile("ne_50m_admin_1_states_provinces.geojson", 2325694, "1a362ae0bfbe1f2768071e58a2905a5561039703"))


def folder(projects_dir: Path) -> Path:
    return Path(projects_dir).parent / "outlines"


def installed(projects_dir: Path) -> bool:
    return all((folder(projects_dir) / f.name).is_file() for f in FILES)


@functools.lru_cache(maxsize=4)
def _features(path: str, stamp: float) -> dict[str, dict[str, Any]]:
    """id -> feature. Property names come in capitals for countries and in small letters for states."""
    out: dict[str, dict[str, Any]] = {}
    for f in json.loads(Path(path).read_text(encoding="utf-8")).get("features", []):
        p = {k.lower(): v for k, v in (f.get("properties") or {}).items()}
        state = "iso_3166_2" in p
        key = str(p.get("iso_3166_2") if state else p.get("adm0_a3") or p.get("iso_a3") or "")
        if key and f.get("geometry"):
            out[key] = {"names": {"en": p.get("name_en") or p.get("name") or key, "pt": p.get("name_pt")},
                        "group": p.get("admin") if state else "", "geometry": f["geometry"]}
    return out


def _all(projects_dir: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for f in FILES:
        p = folder(projects_dir) / f.name
        if p.is_file():
            out |= _features(str(p), p.stat().st_mtime)
    return out


def _title(f: dict[str, Any]) -> str:
    return str(f["names"].get(language().split("-")[0]) or f["names"]["en"])


def entries(projects_dir: Path) -> list[dict[str, str]]:
    """{id, title, group}: countries first, then states with their country as the group."""
    out = [{"id": k, "title": _title(f), "group": str(f["group"] or "")} for k, f in _all(projects_dir).items()]
    return sorted(out, key=lambda e: (e["group"], e["title"]))


def load(projects_dir: Path, wanted: str, detail: float = 0.001, everything: bool = False) -> Traced:
    """The outline of a country or state by id (BRA, BR-SP) or name. Far away pieces (overseas territories) would shrink
    the rest to a corner: they stay out unless `everything`."""
    found = _all(projects_dir)
    if not found:
        raise ValueError(tr("the ready outlines are not installed: download them in Setup, or trace a picture or an SVG"))
    key = wanted.strip().lower()
    hit = next((f for k, f in found.items() if k.lower() == key), None) or next(
        (f for f in found.values() if key in {str(n).lower() for n in f["names"].values() if n}), None)
    if hit is None:
        raise ValueError(tr("no ready outline called {name}", name=wanted))
    g = hit["geometry"]
    if g["type"] == "MultiPolygon" and not everything:
        rings = [np.asarray(p[0], np.float64)[:, :2] for p in g["coordinates"]]
        big = max(rings, key=ring_area)
        lo, size = big.min(0), np.ptp(big, axis=0)
        near = [((r.mean(0) >= lo - size * 0.6) & (r.mean(0) <= lo + size * 1.6)).all() for r in rings]
        g = {"type": "MultiPolygon", "coordinates": [p for p, n in zip(g["coordinates"], near) if n]}
    return from_geometry(g, detail, source=f"Natural Earth: {hit['names']['en']}")
