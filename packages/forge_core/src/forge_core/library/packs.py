"""Packs the user downloads in the browser: the sources that have no official way in for programs, how a zip is
recognised (author and license from its own files) and what is worth importing from it."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from . import archive, licenses

MAX_ITEMS = 600


@dataclass(frozen=True)
class Source:
    id: str
    title: str
    home: str
    description: str
    license: str
    why: str                            # why there is no search here
    types: tuple[str, ...]
    styles: tuple[str, ...]
    author: str = ""                    # when everything there is by one author

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "home": self.home, "description": self.description, "why": self.why,
                "license": licenses.get(self.license).describe(), "types": list(self.types), "styles": list(self.styles)}


_NO_API = "The site has no official way in for programs."
_MIXED = "custom"
SOURCES: dict[str, Source] = {s.id: s for s in [
    Source("kenney", "Kenney", "https://kenney.nl/assets", "Hundreds of packs with one clean look: 3D kits, 2D tiles, UI, icons and sounds.",
           "cc0", _NO_API, ("model", "image", "sound"), ("lowpoly", "pixel", "other"), "Kenney"),
    Source("quaternius", "Quaternius", "https://quaternius.com", "Low-poly kits: characters, animals, nature, sci-fi, medieval, and the animation library.",
           "custom", _NO_API + " Each kit is CC0 or uses the Quaternius Asset License: the zip says which.", ("model",), ("lowpoly",), "Quaternius"),
    Source("kaykit-itch", "KayKit (itch.io)", "https://kaylousberg.itch.io", "The newer KayKit packs that are not in the author's GitHub.",
           "cc0", _NO_API, ("model",), ("lowpoly",), "Kay Lousberg"),
    Source("opengameart", "OpenGameArt", "https://opengameart.org", "Sprites, tilesets, music and sounds by many authors.",
           _MIXED, _NO_API + " Each work has its own license: check it on the page.", ("image", "sound", "model"), ("pixel", "other")),
    Source("freesound", "Freesound", "https://freesound.org", "Huge collection of recorded sounds.", _MIXED,
           "Its API is free only for non-commercial use, so download on the site. Each sound is CC0, CC BY or CC BY-NC.", ("sound",), ("realistic",)),
    Source("sonniss", "Sonniss GDC bundles", "https://sonniss.com/gameaudiogdc", "Many gigabytes of professional sound effects, a new bundle every year.",
           "sonniss-gdc", _NO_API, ("sound",), ("realistic",), "Sonniss"),
    Source("polypizza", "Poly Pizza", "https://poly.pizza", "Search for low-poly models by many authors.", _MIXED,
           "Its API needs an account. Each model is CC0 or CC BY.", ("model",), ("lowpoly",)),
    Source("smithsonian", "Smithsonian 3D", "https://3d.si.edu/cc0", "Museum scans: fossils, statues, space suits, aircraft.", _MIXED,
           "Its search does not say the license of each model: only the ones marked CC0 are free.", ("model",), ("realistic",)),
    Source("objaverse", "Objaverse / Sketchfab", "https://sketchfab.com/features/free-3d-models", "Models by many authors, with very different quality and licenses.",
           _MIXED, "Each model has its own license, some non-commercial: check it on its page.", ("model",), ("other",)),
    Source("fab", "Fab", "https://www.fab.com", "Epic's store, with free assets and monthly free content.", "fab-standard",
           "Needs an Epic account; assets are added through the launcher or the site.", ("model", "material"), ("realistic",)),
]}


@dataclass
class Guess:
    source: str = ""
    title: str = ""
    author: str = ""
    license: str = ""
    url: str = ""

    def as_dict(self) -> dict[str, str]:
        return dict(self.__dict__)


@dataclass
class Contents:
    """What a zip has, by type: names inside the zip."""

    models: list[str] = field(default_factory=list)
    sounds: list[str] = field(default_factory=list)
    hdris: list[str] = field(default_factory=list)
    materials: dict[str, dict[str, str]] = field(default_factory=dict)      # name -> {albedo: file, normal: file…}
    images: list[str] = field(default_factory=list)
    previews: dict[str, str] = field(default_factory=dict)                  # model stem -> picture

    def matching(self, text: str) -> "Contents":
        """Only the pieces with `text` (lowercase) in their name."""
        def keep(xs: list[str]) -> list[str]:
            return [x for x in xs if text in x.lower()]

        return Contents(keep(self.models), keep(self.sounds), keep(self.hdris),
                        {k: v for k, v in self.materials.items() if text in k.lower()}, keep(self.images), self.previews)

    def groups(self) -> list[dict[str, Any]]:
        rows = [("model", self.models), ("material", list(self.materials)), ("hdri", self.hdris), ("sound", self.sounds),
                ("image", self.images)]
        return [{"type": t, "count": len(x), "samples": [PurePosixPath(n).stem for n in x[:6]],
                 # the pictures of a 3D kit are its textures and previews
                 "default": not (t == "image" and (self.models or self.materials))} for t, x in rows if x]


# ---------------------------------------------------------------- whose it is

def _title(text: str) -> str:
    line = next((x.strip() for x in text.splitlines() if x.strip(" \t-=*#")), "")
    line = re.sub(r"\s*\(?v?\d+(\.\d+)*\)?\s*$", "", line).replace(" : ", " ")
    return line[:80] if 2 < len(line) and not re.search(r"licen[sc]e|copyright", line, re.I) else ""


def _tidy(stem: str) -> str:
    stem = re.sub(r"(?i)([_\- ]v?\d+(\.\d+)+|[_\- ]?\(\d+\)|[_\-](zip|free|standard))+$", "", stem)
    return re.sub(r"[_\-]+", " ", stem).strip().title()


def recognise(filename: str, names: list[str], texts: list[str]) -> Guess:
    text = "\n".join(texts)
    low, joined = text.lower(), " ".join(names[:400]).lower()
    stem = PurePosixPath(filename).stem
    g = Guess(title=next((t for x in texts if (t := _title(x))), "") or _tidy(stem), license=licenses.from_text(text))
    # KayKit's files thank other authors, so the maker is looked for before the mention
    for sid, words, url in (("kaykit-itch", ("kaylousberg", "kay lousberg", "kaykit"), "https://kaylousberg.itch.io"),
                            ("quaternius", ("quaternius",), "https://quaternius.com"),
                            ("kenney", ("kenney.nl", "kenney (", "by kenney"), "https://kenney.nl/assets"),
                            ("sonniss", ("sonniss",), "https://sonniss.com/gameaudiogdc")):
        if any(w in low for w in words) or words[0] in filename.lower() or (sid == "sonniss" and "sonniss" in joined):
            s = SOURCES[sid]
            g.source, g.author, g.url = sid, s.author, url
            g.license = g.license or ("" if s.license == "custom" else s.license)
            return g
    m = re.match(r"^([A-Za-z0-9]+?)_(?:LQ-|SQ-|HQ-)?\d+K(?:-(?:JPG|PNG))?$", stem)
    if m and any(re.search(r"_\d+k.*_(color|normalgl|roughness|hdr)\.", n.lower()) for n in names):
        g.source, g.title, g.author, g.license, g.url = "ambientcg", m[1], "ambientCG", "cc0", f"https://ambientcg.com/a/{m[1]}"
    return g


# ---------------------------------------------------------------- what is in it

_MAP = re.compile(r"^(?P<base>.+?)[_\-. ](?P<map>basecolor|base_color|albedo|color|diffuse|diff|normalgl|normal_gl|nor_gl|"
                  r"normaldx|normal_dx|nor_dx|normal|roughness|rough|ambientocclusion|occlusion|ao|displacement|disp|height|"
                  r"metalness|metallic|metal|opacity|alpha)(?:[_\-](?P<res>\d+k))?$", re.I)
_MAPS = {"basecolor": "albedo", "base_color": "albedo", "albedo": "albedo", "color": "albedo", "diffuse": "albedo", "diff": "albedo",
         "normalgl": "normal", "normal_gl": "normal", "nor_gl": "normal", "normal": "normal", "normaldx": "normal_dx",
         "normal_dx": "normal_dx", "nor_dx": "normal_dx", "roughness": "roughness", "rough": "roughness", "ambientocclusion": "ao",
         "occlusion": "ao", "ao": "ao", "displacement": "height", "disp": "height", "height": "height", "metalness": "metallic",
         "metallic": "metallic", "metal": "metallic", "opacity": "opacity", "alpha": "opacity"}
_TWICE = re.compile(r"(^|/)(retina|double|double size|hd|@2x|side|isometric|fbx[^/]*|vector|psd|source)(/|$)", re.I)
_PREVIEW = re.compile(r"(^|/)(previews?|thumbs?|thumbnails?|samples?|screenshots?)(/|$)|(^|/)(preview|sample|contents|cover|icon)\.[a-z]+$", re.I)


def model_stem(name: str) -> str:
    return re.sub(r"(\.gltf\.glb|\.[a-z0-9]+)$", "", PurePosixPath(name).name, flags=re.I)


def classify(names: list[str]) -> Contents:
    """Splits the files by what they are, keeping one format of each model and dropping double-size copies."""
    out = Contents()
    rank = {".glb": 0, ".gltf": 1, ".obj": 2}
    best: dict[str, str] = {}
    pictures: list[str] = []
    sets: dict[str, dict[str, str]] = {}
    for n in sorted(names):
        ext = PurePosixPath(n).suffix.lower()
        if ext in rank:
            # the same model in another format sits in another folder of the pack: the name tells they are one
            k = model_stem(n).lower()
            if k not in best or rank[ext] < rank[PurePosixPath(best[k]).suffix.lower()]:
                best[k] = n
        elif ext in archive.SOUNDS:
            out.sounds.append(n)
        elif ext in archive.SKIES and not _MAP.match(PurePosixPath(n).stem):
            out.hdris.append(n)
        elif ext in archive.IMAGES:
            m = _MAP.match(PurePosixPath(n).stem)
            if m:
                key = f"{PurePosixPath(n).parent.as_posix()}/{m['base']}".removeprefix("./")
                sets.setdefault(key, {}).setdefault(_MAPS[m["map"].lower()], n)
            else:
                pictures.append(n)
    out.models = sorted(best.values())
    for key, maps in sets.items():
        # a color alone is just a picture; next to a model the maps are that model's textures
        if "albedo" in maps and len(maps) >= 2:
            if not out.models:
                out.materials[key] = maps
        else:
            pictures += maps.values()
    for n in sorted(pictures):
        if _PREVIEW.search(n):
            out.previews.setdefault(PurePosixPath(n).stem.lower(), n)
        elif not _TWICE.search(n) and not (out.hdris or out.materials):
            out.images.append(n)
    seen: dict[str, str] = {}
    for n in out.sounds:                # the same sound in two formats: the first, wav before the others
        k = str(PurePosixPath(n).with_suffix("")).lower()
        if k not in seen or n.lower().endswith(".wav"):
            seen[k] = n
    out.sounds = sorted(seen.values())
    return out


def inspect(path: Path) -> tuple[Guess, Contents]:
    """Recognises a zip without unpacking it."""
    with zipfile.ZipFile(path) as z:
        infos = archive.members(z)
        names = [i.filename for i in infos]
        texts = []
        for i in sorted(infos, key=lambda i: i.filename.count("/")):
            p = PurePosixPath(i.filename)
            if p.suffix.lower() in (".txt", ".md") and i.file_size < 200_000 and re.search(r"licen[sc]e|readme|credits", p.name, re.I):
                texts.append(z.read(i).decode("utf-8", "replace"))
                if len(texts) == 4:
                    break
        texts.sort(key=lambda t: 0 if "licen" in t.lower()[:1500] else 1)
    return recognise(path.name, names, texts), classify(names)


def look(path: Path) -> tuple[Guess, Contents]:
    """The same for a zip or a single file."""
    if path.suffix.lower() == ".zip":
        return inspect(path)
    return recognise(path.name, [path.name], []), classify([path.name])


def files_for(c: Contents, types: set[str]) -> set[str]:
    """Names to unpack for the chosen types (what models need is added by the caller)."""
    out: set[str] = set()
    if "model" in types:
        out |= set(c.models) | set(c.previews.values())
    if "material" in types:
        out |= {f for m in c.materials.values() for f in m.values()}
    for t, x in (("hdri", c.hdris), ("sound", c.sounds), ("image", c.images)):
        if t in types:
            out |= set(x)
    return out
