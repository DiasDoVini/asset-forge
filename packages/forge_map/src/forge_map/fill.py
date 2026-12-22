"""Fill a map from a prompt: "dense dead forest in the jungle, gas lamps along the lanes, graves near the river, night".

The prompt is split into clauses; each clause picks a fill preset (by keywords, English or Portuguese), where it goes
(regions or along paths) and a density word. Look words (night, dusk, fog, day) change the render lighting. With
`use_llm`, a local model (Ollama) first rewrites free text into clauses that use these words; without it (or when it
is unavailable) the keyword parser alone is used, so the result is deterministic.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .doc import Look, MapDoc, ScatterItem, ScatterRule, new_id
from .themes import theme as get_theme


@dataclass(frozen=True)
class FillPreset:
    id: str
    title: str
    keywords: tuple[str, ...]
    role: str | None = None                       # theme scatter role
    kinds: tuple[str, ...] = ()                   # explicit kinds when there is no role
    density: float = 2.0
    min_distance: float = 3.0
    mode: str = "area"
    path_distance_max: float | None = None


PRESETS: dict[str, FillPreset] = {p.id: p for p in [
    FillPreset("forest", "Forest", ("forest", "woods", "trees", "tree", "floresta", "mata", "arvores", "bosque"),
               role="forest", density=5, min_distance=3.0),
    FillPreset("dead_forest", "Dead forest", ("dead forest", "dead trees", "dead tree", "arvores mortas",
                                              "floresta morta", "galhos secos"), kinds=("dead_tree",), density=4,
               min_distance=3.0),
    FillPreset("rocks", "Rocks", ("rocks", "stones", "boulders", "rock", "pedras", "rochas", "pedregulhos"),
               kinds=("rock",), density=1.2, min_distance=3.0),
    FillPreset("cliffs", "Cliffs", ("cliffs", "cliff", "crags", "penhascos", "falesias", "rochedos"),
               kinds=("cliff",), density=0.3, min_distance=7.0),
    FillPreset("graves", "Graveyard", ("graves", "gravestones", "tombstones", "graveyard", "cemetery", "tumulos",
                                       "lapides", "cemiterio", "sepulturas"), kinds=("grave",), density=3,
               min_distance=1.8),
    FillPreset("lamps", "Lamps", ("lamps", "lamp posts", "street lights", "gas lamps", "lampposts", "lanterns",
                                  "postes", "lampioes", "lampiao", "lanternas"), kinds=("lamp",), density=1,
               min_distance=10, mode="along_path", path_distance_max=1.0),
    FillPreset("fences", "Fences", ("fences", "fence", "railings", "wrought iron", "cercas", "grades", "gradis"),
               kinds=("fence",), density=1, min_distance=2.4, mode="along_path", path_distance_max=0.6),
    FillPreset("bushes", "Bushes", ("bushes", "brush", "shrubs", "hedges", "arbustos", "moitas", "sebes", "mato"),
               kinds=("bush",), density=6, min_distance=1.6),
    FillPreset("flowers", "Flowers", ("flowers", "wildflowers", "flores"), kinds=("flowers",), density=6,
               min_distance=1.2),
    FillPreset("ruins", "Ruins", ("ruins", "ruin", "mausoleum", "mausoleums", "ruinas", "mausoleu", "mausoleus"),
               kinds=("ruin",), density=0.2, min_distance=10),
    FillPreset("statues", "Statues", ("statues", "statue", "angels", "estatuas", "estatua", "anjos"),
               kinds=("statue",), density=0.4, min_distance=6),
    FillPreset("fires", "Fires", ("braziers", "fires", "torches", "campfires", "fogueiras", "braseiros", "tochas"),
               kinds=("brazier",), density=0.4, min_distance=7),
    FillPreset("clutter", "Clutter", ("crates", "barrels", "clutter", "caixas", "barris", "caixotes"),
               kinds=("crate",), density=1.5, min_distance=2),
]}

WHERE = {
    "jungle": ("jungle", "selva", "jungles"),
    "base": ("base", "bases"),
    "forest": ("forest region",),
    "town": ("town", "village", "cidade", "vila", "vilarejo"),
    "plaza": ("plaza", "praca", "square"),
    "river": ("river", "rio", "riverbank", "banks", "margens", "margem"),
    "lane": ("lane", "lanes", "rota", "rotas"),
    "road": ("road", "roads", "street", "streets", "estrada", "estradas", "rua", "ruas", "caminho", "caminhos"),
    "edges": ("edges", "border", "borders", "outside", "bordas", "borda", "fora"),
}
DENSE = ("dense", "thick", "lots of", "many", "packed", "denso", "densa", "muitos", "muitas", "cheio", "fechada")
SPARSE = ("sparse", "few", "scattered", "a few", "some", "esparso", "esparsa", "poucos", "poucas", "alguns",
          "algumas", "espalhados")
LOOKS = {
    "night": (("night", "noite", "moonlight", "luar"), dict(tint="#8f9fd6", ambient=0.72, glow=1.7, vignette=0.45)),
    "dusk": (("dusk", "twilight", "sunset", "entardecer", "crepusculo", "por do sol"),
             dict(tint="#d9c4cf", ambient=0.9, glow=1.3, vignette=0.35)),
    "fog": (("fog", "mist", "foggy", "neblina", "nevoa", "bruma"), dict(vignette=0.55, relief=0.8)),
    "day": (("day", "sunny", "daylight", "dia", "ensolarado"), dict(tint="#ffffff", ambient=1.0, glow=0.6,
                                                                    vignette=0.2)),
}


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text) for w in words)


@dataclass
class FillPlan:
    rules: list[ScatterRule] = field(default_factory=list)
    look: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"rules": [r.model_dump(mode="json") for r in self.rules], "look": self.look, "notes": self.notes}


def _where_args(where: str | None, doc: MapDoc, preset: FillPreset) -> dict[str, Any]:
    kinds = {r.kind for r in doc.regions}
    path_kinds = {p.kind for p in doc.paths}
    if where in ("jungle", "base", "town", "plaza", "forest") and where in kinds:
        return {"regions": [where]}
    if where == "river" and "river" in path_kinds:
        if preset.mode == "along_path":
            return {"paths": ["river"], "path_distance_max": 1.5}
        return {"paths": ["river"], "path_distance_min": -1.0, "path_distance_max": 4.0}
    if where in ("lane", "road"):
        ks = [k for k in (["lane"] if where == "lane" else ["road", "trail", "lane"]) if k in path_kinds] or ["road"]
        if preset.mode == "along_path":
            return {"paths": ks}
        return {"paths": ks, "path_distance_min": 0.5, "path_distance_max": 5.0}
    if where == "edges":
        return {"exclude_regions": ["base", "jungle", "town", "plaza", "objective"], "path_distance_min": 3.0}
    # anywhere: keep bases, objective pits and plazas clear
    return {"exclude_regions": ["base", "objective", "plaza"]}


def keyword_plan(prompt: str, doc: MapDoc) -> FillPlan:
    th = get_theme(doc.theme_preset)
    plan = FillPlan()
    text = _norm(prompt)
    for key, (words, look) in LOOKS.items():
        if _has(text, words):
            plan.look.update(look)
            plan.notes.append(f"look: {key}")
    clauses = [c.strip() for c in re.split(r"[,;.\n]| and | e | with | com ", text) if c.strip()]
    seen = 0
    for clause in clauses:
        # longest keyword first so "dead trees" wins over "trees"
        found = None
        best = 0
        for p in PRESETS.values():
            for w in p.keywords:
                if len(w) > best and _has(clause, (w,)):
                    found, best = p, len(w)
        if found is None:
            continue
        where = next((k for k, ws in WHERE.items() if _has(clause, ws)), None)
        factor = 1.8 if _has(clause, DENSE) else 0.5 if _has(clause, SPARSE) else 1.0
        items = th.items(found.role) if found.role else []
        if not items:
            items = [ScatterItem(kind=k) for k in found.kinds]
        seen += 1
        rule = ScatterRule(id=new_id("scatter-"), name=f"{found.title}" + (f" ({where})" if where else ""),
                           items=items, density=round(found.density * factor, 3), min_distance=found.min_distance,
                           mode=found.mode, seed=seen, align_to_path=found.mode == "along_path",
                           path_distance_max=found.path_distance_max, object_distance_min=1.5)
        for k, v in _where_args(where, doc, found).items():
            setattr(rule, k, v)
        plan.rules.append(rule)
        plan.notes.append(f"{found.id}: {where or 'anywhere'} x{factor}")
    return plan


def llm_rewrite(prompt: str) -> str | None:
    """Asks the local LLM to restate the prompt as short clauses with the known words. None when unavailable."""
    try:
        import httpx

        from forge_core import local_llm
    except ImportError:
        return None
    words = ", ".join(sorted({p.keywords[0] for p in PRESETS.values()}))
    places = ", ".join(sorted(WHERE))
    system = ("Rewrite the user's description of a game map as short English clauses separated by commas. Each "
              f"clause names ONE of: {words}; optionally a place: in the {places}; optionally dense or sparse. Add "
              "night, dusk, fog or day if the user implies a time of day or weather. Output only the clauses.")
    try:
        model = local_llm.pick_model(False)
        r = httpx.post(f"{local_llm.URL}/api/chat", timeout=60, json={
            "model": model, "stream": False, "think": False, "options": {"temperature": 0.2, "num_predict": 200},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]})
        r.raise_for_status()
        text = r.json().get("message", {}).get("content", "")
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip() or None
    except Exception:
        return None


def plan(prompt: str, doc: MapDoc, use_llm: bool = False) -> FillPlan:
    p = keyword_plan(prompt, doc)
    if use_llm:
        rewritten = llm_rewrite(prompt)
        if rewritten:
            p2 = keyword_plan(rewritten, doc)
            if p2.rules or p2.look:
                p2.notes.insert(0, f"llm: {rewritten}")
                return p2
    return p


def apply(doc: MapDoc, fp: FillPlan, replace: bool = False) -> MapDoc:
    d = doc.model_copy(deep=True)
    if replace:
        d.scatter = []
    d.scatter.extend(fp.rules)
    if fp.look:
        d.look = Look.model_validate({**d.look.model_dump(), **fp.look})
    return d
