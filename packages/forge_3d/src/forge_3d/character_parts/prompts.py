"""Edit instructions that turn one approved concept into clean references for 3D generation.

Rules behind the wording: always derive from the approved picture (never from another edit), say what must stay before what
changes, and ask for light the texture baker can live with. A head whose face is *described* again loses its identity, so
the head instruction only takes things away. Things a character may not have (hair, gloves) are not named either: the editor
adds what it reads.
"""
from __future__ import annotations

LIGHT = "Even neutral white studio lighting, no rim light, no colored light, no hard shadows, no shadow on the ground."
BACKGROUND = "Plain light gray background."

HEAD = (
    "Close-up portrait of the head. Keep this exact same head, unchanged: same head shape and silhouette, same top of the head, "
    "same face, eyes, eyebrows, nose, mouth and skin tone, and everything that grows on the head, cheeks and chin stays exactly as "
    "it is, same art style. Only do this: remove {remove}all clothing, armor, "
    "collar and accessories below the chin, so the neck is uncovered{neck}; turn the head to a straight front view, looking at the "
    "camera, with a calm neutral expression and closed lips. Open eyes with a dark pupil and visible white sclera.{notes} " + LIGHT + " " + BACKGROUND +
    " The whole head is visible with a margin around it.")

BODY = (
    "Turn this into a clean 3D character body reference: one single figure, whole body from the top of the head to the footwear, "
    "perfectly straight front view, symmetrical A-pose, arms straight and held 40 degrees away from the body, legs straight and "
    "slightly apart, hands empty, open and relaxed, with separated fingers, wearing exactly what they wear in the picture."
    "{remove}{hair} Keep the same head, face, body proportions, clothes, footwear, colors and art style: {outfit}.{notes} "
    + LIGHT + " " + BACKGROUND)

HAIR_UP = " The hair is pinned up close to the head, nothing hangs on the neck or shoulders."

ITEM = (
    "Show only the {item} from this picture, alone, nothing else: no person, no hands, no body, no other objects. Keep its exact "
    "design, colors, materials and art style. {view} The whole object is visible, centered, large, with a margin around it. "
    "It is complete, including the parts that were hidden. " + LIGHT + " " + BACKGROUND)

DESCRIBED_ITEM = (
    "In the same art style, colors and materials as this picture, show only one new object: {item}. Nothing else: no person, no "
    "hands, no body, no other objects. {view} The whole object is visible, centered, large, with a margin around it. "
    + LIGHT + " " + BACKGROUND)

VIEWS = {
    "held": "Straight front view, standing upright: the handle at the bottom, the business end at the top.",
    "worn": "Straight front view, upright, the way it sits when worn, empty inside.",
    "free": "Straight front view, upright.",
}

CONCEPT = (
    "{style}full body character concept, {prompt}, single character, standing, front view, head to feet visible, relaxed pose with "
    "arms away from the body, neutral studio lighting, plain light gray background")


def listed(names: list[str]) -> str:
    names = [n.strip() for n in names if n.strip()]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


def note(text: str | None) -> str:
    return f" {text.strip().rstrip('.')}." if text and text.strip() else ""


def head(remove: list[str] = (), notes: str | None = None) -> str:
    what = listed(list(remove))
    return HEAD.format(remove=f"the {what}, " if what else "", neck=" and ends in a clean cut, no shoulders", notes=note(notes))


def body(remove: list[str] = (), outfit: str | None = None, notes: str | None = None, hair_up: bool = False) -> str:
    what = listed(list(remove))
    return BODY.format(remove=f" Remove the {what}." if what else "", hair=HAIR_UP if hair_up else "", outfit=(outfit or "the same outfit as in the picture").strip().rstrip("."),
                       notes=note(notes))


def item(description: str, slot_view: str = "free", from_concept: bool = True) -> str:
    return (ITEM if from_concept else DESCRIBED_ITEM).format(item=description.strip().rstrip("."), view=VIEWS[slot_view])
