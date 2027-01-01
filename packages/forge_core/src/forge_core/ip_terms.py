"""Words in a request that pull an image model toward somebody else's character or brand, usually without the person asking for
it. Only a warning: the person decides. Not legal advice, and a clean list does not prove that a result is original."""
from __future__ import annotations

import re
from typing import Any

from .i18n import tr

# pattern -> (what the models tend to draw, wording that avoids it)
TERMS: list[tuple[str, str, str]] = [
    (r"(storm|clone|scout|shock|space)?\s?-?troopers?", "the white-armored soldiers of a famous space saga", "armored soldier, with its own helmet shape and colors"),
    (r"space marines?", "the giant armored soldiers of a well-known tabletop war game", "orbital infantry, slim pressure armor"),
    (r"light\s?sabers?|laser swords?", "the energy swords of a famous space saga", "glowing ceramic blade"),
    (r"jedi|sith|mandalorian|darth|wookiee", "characters of a famous space saga", "a role of your own world"),
    (r"master chief|spartan (armou?r|helmet|soldier)", "the hero of a known shooter", "armored pilot with a split visor"),
    (r"power armou?r", "the bulky suits of two known game series", "motorized exosuit with visible joints"),
    (r"vault (suit|dweller|boy)", "the survivors of a known post-apocalyptic game", "underground colonist overalls"),
    (r"xenomorph|facehugger", "the creature of a horror film series", "eyeless cave predator"),
    (r"iron man|spider-?\s?man|batman|superman|hulk|wolverine|deadpool|captain america|wonder woman|joker", "a comic book character", "an original hero with its own emblem"),
    (r"super mario|luigi|bowser|princess peach|yoshi", "a platform game character", "an original mascot"),
    (r"sonic|knuckles the echidna", "a game mascot", "an original fast animal hero"),
    (r"pok[eé]mon|pikachu|charizard|digimon", "monsters of a known franchise", "an original small creature"),
    (r"zelda|hylian|triforce|master sword", "a known adventure game", "a hero and emblem of your own"),
    (r"kratos|lara croft|geralt|solid snake|tracer|samus|mega\s?man|kirby|pac-?man", "a game character", "an original character"),
    (r"minecraft|creeper|fortnite|roblox|among us|overwatch|world of warcraft|league of legends|genshin", "the look of a known game", "describe the shapes and colors you want"),
    (r"transformers?|optimus|decepticons?|autobots?|gundam|evangelion|mecha godzilla|godzilla", "robots or monsters of a known franchise", "an original machine: say its job and shapes"),
    (r"lego|playmobil|funko|barbie|hot wheels|nerf", "a toy brand", "building-brick toy, collectible figure, toy dart blaster"),
    (r"disney|pixar|dreamworks|ghibli|marvel|dc comics|nintendo|looney tunes", "the style of a studio or brand", "say what you like in it: soft shapes, warm light, thick outlines"),
    (r"harry potter|hogwarts|hobbit|gandalf|sauron|gollum|balrog", "a book and film franchise", "a name and design of your own"),
    (r"mickey( mouse)?|elsa|olaf|shrek|minions?|spongebob|simpsons?|goku|naruto|luffy|hello kitty", "a cartoon or anime character", "an original character"),
    (r"terminator|robocop|predator helmet|darth vader|chewbacca|r2-?d2|ghostbusters", "a film character", "an original design"),
    (r"ferrari|lamborghini|porsche|bugatti|harley( |-)davidson|nike|adidas|coca-?cola|rolex", "a registered brand", "the kind of object, without the brand"),
    (r"glock|desert eagle|ak-?47|m16|ar-?15|beretta|kalashnikov", "a real weapon (the name may be a registered brand)", "compact pistol, assault rifle with a design of its own"),
]
_COMPILED = [(re.compile(rf"(?<![\w-])(?:{p})(?![\w-])", re.I), drawn, instead) for p, drawn, instead in TERMS]
FIELDS = ("prompt", "instruction", "notes", "outfit", "description", "item", "code")


def find(text: str) -> list[dict[str, str]]:
    out, seen = [], set()
    for pattern, drawn, instead in _COMPILED:
        m = pattern.search(text or "")
        if m and m.group(0).lower() not in seen:
            seen.add(m.group(0).lower())
            out.append({"term": m.group(0).strip(), "drawn": drawn, "instead": instead})
    return out


def _texts(value: Any, key: str = "") -> list[str]:
    if isinstance(value, str):
        return [value] if key in FIELDS and key != "code" else []
    if isinstance(value, dict):
        return [t for k, v in value.items() for t in _texts(v, k)]
    if isinstance(value, (list, tuple)):
        return [t for v in value for t in _texts(v, key)]
    return []


def check(params: dict[str, Any]) -> list[dict[str, str]]:
    """Risky terms in the texts of a job."""
    return find("\n".join(_texts(params)))


def warning(found: list[dict[str, str]]) -> str:
    return "\n".join(tr('"{term}" often makes the AI draw {drawn}. If that is not what you want, write for example: {instead}',
                        term=f["term"], drawn=tr(f["drawn"]), instead=f["instead"]) for f in found)
