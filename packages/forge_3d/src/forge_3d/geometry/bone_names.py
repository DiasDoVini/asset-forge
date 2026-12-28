"""Recognises the humanoid skeletons other tools write and gives their bones the names the forge knows.

Everything is mapped to the Unreal mannequin's names (see ``retarget``): Mixamo (``mixamorig:LeftArm``), Character
Creator / AccuRIG (``CC_Base_L_Upperarm``), Cascadeur's own character (``arm_l``, ``stomach``) and the usual
"left upper arm" spellings of Blender rigs. A bone nobody recognises keeps its name.
"""
from __future__ import annotations

import re

from .retarget import FINGERS, MIXAMO_TO_UNREAL

_MIXAMO = re.compile(r"^mixamorig\d*[:_]?")
_CC_BODY = {"BoneRoot": "root", "Hip": "pelvis", "Waist": "spine_01", "Spine01": "spine_02", "Spine02": "spine_03",
            "NeckTwist01": "neck_01", "NeckTwist02": "neck_02", "Head": "Head"}
_CC_LIMB = {"Clavicle": "clavicle", "Upperarm": "upperarm", "Forearm": "lowerarm", "Hand": "hand", "Thigh": "thigh", "Calf": "calf",
            "Foot": "foot", "ToeBase": "ball"}
_CC_FINGER = {"Thumb": "thumb", "Index": "index", "Mid": "middle", "Ring": "ring", "Pinky": "pinky"}
_UNREAL = {"root", "pelvis", "spine_01", "spine_02", "spine_03", "spine_04", "spine_05", "neck_01", "neck_02", "head"} | {
    f"{b}_{s}" for s in "lr" for b in ("clavicle", "upperarm", "lowerarm", "hand", "thigh", "calf", "foot", "ball",
                                       *(f"{f}_0{k}" for f in FINGERS for k in (1, 2, 3)))}
_BODY = {"root": "root", "armature": "root", "hips": "pelvis", "hip": "pelvis", "pelvis": "pelvis", "spine": "spine_01", "stomach": "spine_01",
         "abdomen": "spine_01", "spine1": "spine_02", "spine01": "spine_02", "chest": "spine_03", "spine2": "spine_03", "spine02": "spine_03",
         "upperchest": "spine_03", "neck": "neck_01", "neck1": "neck_01", "head": "Head"}
_LIMB = {"shoulder": "clavicle", "clavicle": "clavicle", "collar": "clavicle", "upperarm": "upperarm", "arm": "upperarm", "forearm": "lowerarm",
         "lowerarm": "lowerarm", "hand": "hand", "wrist": "hand", "upleg": "thigh", "upperleg": "thigh", "thigh": "thigh", "leg": "calf",
         "lowerleg": "calf", "calf": "calf", "shin": "calf", "foot": "foot", "ankle": "foot", "toe": "ball", "toes": "ball", "toebase": "ball",
         "ball": "ball"}
CORE = ("pelvis", "spine_01", "Head", "upperarm_l", "upperarm_r", "lowerarm_l", "lowerarm_r", "thigh_l", "thigh_r", "calf_l", "calf_r",
        "foot_l", "foot_r")


def _plain(name: str) -> str:
    """Without namespace and Blender's ".001" of repeated names."""
    return re.sub(r"\.\d{3}$", "", name.rsplit(":", 1)[-1]).strip()


def _generic(name: str) -> str | None:
    words = [w for w in re.split(r"[^A-Za-z0-9]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()) if w]
    side = None
    for w in ("left", "right", "l", "r"):
        if w in words:
            words.remove(w)
            side = w[0]
            break
    key = "".join(words)
    if side is None:
        return _BODY.get(key)
    return f"{_LIMB[key]}_{side}" if key in _LIMB else None


def source_of(names: list[str]) -> str:
    """mixamo | accurig | unreal | other"""
    plain = [_plain(n) for n in names]
    if any(_MIXAMO.match(n) for n in names) or {"Hips", "LeftUpLeg", "LeftForeArm"} <= set(plain):
        return "mixamo"
    if sum(n.startswith("CC_Base_") for n in plain) >= 5:
        return "accurig"
    if len(_UNREAL & {n.lower() for n in plain}) >= 10:
        return "unreal"
    return "other"


def unreal_names(names: list[str]) -> dict[str, str]:
    """{name in the file: Unreal name}. Never maps two bones to the same name (the first, closest to the root, wins)."""
    kind = source_of(names)
    out: dict[str, str] = {}
    taken: set[str] = set()
    for name in names:
        p = _plain(name)
        new = None
        if kind == "mixamo":
            new = MIXAMO_TO_UNREAL.get(_MIXAMO.sub("", p))
        elif kind == "accurig" and p.startswith("CC_Base_"):
            p = p[len("CC_Base_"):]
            new = _CC_BODY.get(p)
            m = re.match(r"^([LR])_(\w+?)(\d?)$", p)
            if new is None and m:
                side = m[1].lower()
                if m[2] in _CC_FINGER and m[3]:
                    new = f"{_CC_FINGER[m[2]]}_0{m[3]}_{side}"
                elif m[2] in _CC_LIMB and not m[3]:
                    new = f"{_CC_LIMB[m[2]]}_{side}"
        elif kind == "unreal":
            new = "Head" if p.lower() == "head" else p.lower() if p.lower() in _UNREAL else p
        else:
            new = _generic(p)
        if new is None or new in taken:
            new = p if kind == "unreal" else _MIXAMO.sub("", _plain(name))
            while new in taken:
                new += "_x"
        taken.add(new)
        out[name] = new
    return out


def missing(names) -> list[str]:
    """Bones a humanoid needs that are not there (Unreal names)."""
    have = set(names)
    return [b for b in CORE if b not in have]
