"""Search across the sources, details, pictures and 3D previews. What the server, MCP and the chat use."""
from __future__ import annotations

import os
import shutil
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from itertools import chain, zip_longest
from pathlib import Path
from typing import Any

from ..i18n import localize, tr
from . import archive, curated, gltf, licenses, net, packs
from .ambientcg import AmbientCG
from .kaykit import KayKit
from .model import Item, Provider, Query
from .polyhaven import PolyHaven

PROVIDERS: dict[str, Provider] = {p.id: p for p in (PolyHaven(), AmbientCG(), KayKit())}
MAX_PREVIEW = 80 << 20

# The sources that match words only know English
_PT = {
    "arvore": "tree", "arvores": "tree", "pedra": "rock", "pedras": "rock", "rocha": "rock", "madeira": "wood", "tijolo": "brick",
    "tijolos": "brick", "grama": "grass", "terra": "ground", "chao": "ground", "piso": "floor", "parede": "wall", "muro": "wall",
    "areia": "sand", "neve": "snow", "gelo": "ice", "agua": "water", "ferro": "iron", "ferrugem": "rust", "ouro": "gold",
    "tecido": "fabric", "couro": "leather", "concreto": "concrete", "asfalto": "asphalt", "estrada": "road", "rua": "street",
    "telhado": "roof", "telha": "roof", "marmore": "marble", "azulejo": "tiles", "musgo": "moss", "folha": "leaves", "folhas": "leaves",
    "flor": "flower", "planta": "plant", "floresta": "forest", "praia": "beach", "deserto": "desert", "montanha": "mountain", "ceu": "sky",
    "noite": "night", "sol": "sun", "nublado": "overcast", "casa": "house", "castelo": "castle", "torre": "tower", "ponte": "bridge",
    "porta": "door", "janela": "window", "cerca": "fence", "escada": "stairs", "mesa": "table", "cadeira": "chair", "cama": "bed",
    "sofa": "couch", "estante": "shelf", "lampada": "lamp", "luminaria": "lamp", "tocha": "torch", "vela": "candle", "lanterna": "lantern",
    "barril": "barrel", "barris": "barrel", "caixa": "box", "caixote": "crate", "bau": "chest", "chave": "key", "moeda": "coin",
    "moedas": "coin", "espada": "sword", "machado": "axe", "escudo": "shield", "arco": "bow", "flecha": "arrow", "martelo": "hammer",
    "cajado": "staff", "livro": "book", "garrafa": "bottle", "panela": "pot", "prato": "plate", "faca": "knife", "comida": "food",
    "esqueleto": "skeleton", "cavaleiro": "knight", "mago": "mage", "barbaro": "barbarian", "ladrao": "rogue", "personagem": "character",
    "inimigo": "enemy", "carro": "car", "navio": "ship", "barco": "boat", "nave": "spaceship", "predio": "building", "cidade": "city",
    "abobora": "pumpkin", "tumulo": "grave", "cemiterio": "graveyard", "caixao": "coffin", "masmorra": "dungeon", "espaco": "space",
    "de": "", "do": "", "da": "", "com": "", "um": "", "uma": "",
}


def english(text: str) -> str:
    out = []
    for w in text.lower().split():
        plain = "".join(c for c in unicodedata.normalize("NFD", w) if not unicodedata.combining(c))
        out.append(_PT.get(plain, w))
    return " ".join(x for x in out if x) or text


def provider(pid: str) -> Provider:
    if pid not in PROVIDERS:
        raise KeyError(pid)
    return PROVIDERS[pid]


def item(item_id: str) -> Item:
    pid, _, key = item_id.partition(":")
    try:
        return provider(pid).item(key)
    except KeyError:
        raise KeyError(tr("there is no item {item} in the library", item=item_id[:120])) from None


def sources() -> dict[str, Any]:
    """Sources, collections and licenses. Contacts nobody."""
    return localize({"search": [p.describe() for p in PROVIDERS.values()], "import": [s.describe() for s in packs.SOURCES.values()],
                     "collections": [c.describe() for c in curated.COLLECTIONS.values()],
                     "licenses": [x.describe() for x in licenses.LICENSES.values()]},
                    frozenset({"title", "description", "why", "note", "name"}))


def _plan(text: str, type: str, style: str, collection: str, group: str, offset: int, limit: int) -> list[tuple[Provider, Query]]:
    if not collection:
        return [(p, Query(text, type, style, group, (), offset, limit)) for p in PROVIDERS.values()
                if (not style or style in p.styles) and (not type or type in p.types)]
    if collection not in curated.COLLECTIONS:
        raise KeyError(tr("unknown collection: {name}", name=collection))
    return [(PROVIDERS[pid], Query(f"{q.text} {text}".strip(), type or q.type, "", q.group, q.ids, offset, limit))
            for pid, q in curated.COLLECTIONS[collection].parts if not (type and q.type and q.type != type)]


def search(text: str = "", type: str = "", style: str = "", source: str = "", use: str = "", collection: str = "", group: str = "",
           offset: int = 0, limit: int = 30) -> dict[str, Any]:
    """Results of all the sources, interleaved. A source that fails is reported and does not stop the others."""
    text, limit = " ".join(text.split())[:120], max(1, min(100, limit))
    plan = [(p, q) for p, q in _plan(text, type, style, collection, group, offset, limit)
            if (not source or p.id == source) and (not use or licenses.get(p.license).use == use)]

    def ask(p: Provider, q: Query) -> tuple[list[Item], int]:
        if q.text and p.id != "polyhaven":          # its own search understands other languages
            q.text = english(q.text)
        return p.search(q)

    errors: dict[str, str] = {}
    lists, total, more = [], 0, False
    with ThreadPoolExecutor(max(1, len(plan))) as pool:
        for p, job in [(p, pool.submit(ask, p, q)) for p, q in plan]:
            try:
                items, n = job.result()
            except net.LibraryError as e:
                errors[p.id] = str(e)
                continue
            except (KeyError, TypeError, ValueError, AttributeError):      # its API changed
                errors[p.id] = tr("the answer of {host} could not be read", host=p.title)
                continue
            lists.append(items)
            total += n
            more = more or n > offset + limit
    unique = {i.id: i for i in chain.from_iterable(zip_longest(*lists)) if i is not None}
    return {"items": localize([i.summary() for i in unique.values()], frozenset({"note"})), "total": total, "more": more, "errors": errors,
            "offset": offset, "limit": limit}


def details(item_id: str) -> dict[str, Any]:
    return localize(item(item_id).detail(), frozenset({"note"}))


def thumb(item_id: str) -> Path:
    """A small picture of the item, through this computer. The address always comes from the source, never from the caller."""
    pid, _, key = item_id.partition(":")
    url = provider(pid).thumb_url(key)
    if not url:
        raise KeyError(item_id)
    return net.thumbnail(url)


def preview(item_id: str) -> Path:
    """GLB of a model at its lightest version. Downloads it: only when the person asks to see it."""
    it = item(item_id)
    if it.type != "model" or not it.previewable:
        raise KeyError(item_id)
    v = it.variant()
    if v.size > MAX_PREVIEW:
        raise net.LibraryError(tr("{name} is too large ({size} MB)", name=it.title, size=round(v.size / 1e6)))
    return packed(net.fetch_all(v.files), v.files[0].path)


def packed(files: dict[str, Path], main: str) -> Path:
    """The model as a single GLB, kept in the cache."""
    src = files[main]
    if src.suffix.lower() != ".gltf":
        return src
    dest = src.parent / "packed.glb"
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=src.parent) as tmp:
            assemble(files, Path(tmp))
            made = gltf.pack(Path(tmp) / main, Path(tmp) / "packed.glb")
            os.replace(made, dest)
    return dest


def assemble(files: dict[str, Path], dest: Path) -> list[Path]:
    """Puts together in one folder the files that the cache keeps apart."""
    out = []
    for name, src in files.items():
        safe = archive.safe_name(name)
        if safe is None:
            raise net.LibraryError(tr("address not allowed: {url}", url=name[:200]))
        target = dest / safe
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(src, target)
        except OSError:
            shutil.copyfile(src, target)
        out.append(target)
    return out
