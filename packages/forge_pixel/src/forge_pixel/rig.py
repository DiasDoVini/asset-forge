"""Bone-based character assembly (2D rig) to test how the parts fit, without opening Unity.

The skeleton data follows the layout of a reference Unity game:
- `RigLayout.cs`: bones (name, parent, position in px relative to the parent, Y up; the root is at the feet),
  each part's bone and the draw order (`PartId`, back to front);
- `ClipFactory.cs`: poses (angles in degrees, +CCW: arm/leg + = forward; `hipsY` = hip height
  in px);
- each sprite's pivot is the `.meta`'s (= forge_pixel's spec table): the pivot sits at the bone's origin.

The composition imitates what Unity does with "point" filter sprites: each output pixel (at its center)
is taken to sprite space by the inverse transform and gets the texel that falls there. At `scale=1` it is
the 1x reading; at `scale=6` it is how the game camera (~5–6 screen px per art px) shows the rotation.

    rig = Rig.profile()
    comp = rig.compose(parts, POSES["idle"], scale=1)      # parts: {"thigh_R": Image, ...}
    rep = joint_report(rig, new_parts, cur_parts, POSES)   # seams: holes, outline, width

Coordinates: world in art px, Y up, origin at the root (feet). Sprites with origin at the bottom
left corner (like the `.meta`).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image

from forge_core.i18n import tr
from .spec import OUTLINE_COLOR, AssetSpec, default_specs
from .palette import hex_to_rgb

Pose = Mapping[str, float]          # bone -> degrees (+ "hipsY" -> px)
HIPS_Y = "hipsY"
_EPS = 1e-4                         # tie-break for samples exactly on a texel's edge


# ---------------------------------------------------------------- game data

@dataclass(frozen=True)
class Bone:
    name: str
    parent: str
    pos: tuple[float, float]


# RigLayout.Bones (px relative to the parent; the root is at the feet)
PROFILE_BONES: tuple[Bone, ...] = (
    Bone("hips", "", (0, 14)),
    Bone("thigh_L", "hips", (-1.5, 0)), Bone("shin_L", "thigh_L", (0, -7)),
    Bone("thigh_R", "hips", (1.5, 0)), Bone("shin_R", "thigh_R", (0, -7)),
    Bone("torso", "hips", (0, -1)),
    Bone("head", "torso", (0, 13)),
    Bone("upper_arm_L", "torso", (-1, 12)), Bone("forearm_L", "upper_arm_L", (0, -6)),
    Bone("hand_L", "forearm_L", (0, -6)),
    Bone("upper_arm_R", "torso", (1, 12)), Bone("forearm_R", "upper_arm_R", (0, -6)),
    Bone("hand_R", "forearm_R", (0, -6)),
    Bone("cape_0", "torso", (-3, 12)), Bone("cape_1", "cape_0", (0, -8)),
    Bone("back", "torso", (-4, 6)),
    # weapon sockets (CharacterRig.MakeSocket): children of the hand, 1 px below its origin
    Bone("weapon_L", "hand_L", (0, -1)), Bone("weapon_R", "hand_R", (0, -1)),
)

# PartId (enum order = draw order, back to front) -> bone (RigLayout.PartBone)
PROFILE_PARTS: tuple[tuple[str, str], ...] = (
    ("cape_1", "cape_1"), ("cape_0", "cape_0"), ("back", "back"),
    ("arm_up_L", "upper_arm_L"), ("arm_low_L", "forearm_L"), ("hand_L", "hand_L"),
    ("weapon_L", "weapon_L"),          # RigLayout.WeaponSort: right above the hand (the back one stays behind the torso)
    ("thigh_L", "thigh_L"), ("shin_L", "shin_L"), ("boot_L", "shin_L"),
    ("pelvis", "hips"), ("thigh_R", "thigh_R"), ("shin_R", "shin_R"), ("boot_R", "shin_R"),
    ("torso", "torso"),
    ("head", "head"), ("hair", "head"), ("hat", "head"),
    ("arm_up_R", "upper_arm_R"), ("arm_low_R", "forearm_R"), ("hand_R", "hand_R"),
    ("weapon_R", "weapon_R"),
)

# part -> spec preset (pivot)
PART_SPEC: dict[str, str] = {
    "cape_0": "cape", "cape_1": "cape", "back": "back", "pelvis": "pelvis", "torso": "torso",
    "head": "head", "hair": "hair", "hat": "hat",
    # weapon: pivot at the top of the handle (grip), blade down; the default is the sword, change with
    # rig.pivots["weapon_R"] = spec.pivot_xy() for dagger/pickaxe
    "weapon_L": "sword", "weapon_R": "sword",
    **{f"{p}_{s}": ("hand" if p == "hand" else "boot" if p == "boot" else "limb")
       for p in ("arm_up", "arm_low", "hand", "thigh", "shin", "boot") for s in "LR"},
}

# ClipFactory.Idle and keyframes of other clips (with Idle underneath)
IDLE: dict[str, float] = {
    HIPS_Y: 14, "torso": 0, "head": 0,
    "upper_arm_L": 6, "forearm_L": 4, "hand_L": 75,
    "upper_arm_R": 5, "forearm_R": 25, "hand_R": 120,
    "thigh_L": 4, "shin_L": -4, "thigh_R": -4, "shin_R": 4,
    "cape_0": -4, "cape_1": -6,
}


def _p(**kw: float) -> dict[str, float]:
    d = dict(IDLE)
    d.update({(HIPS_Y if k == "hipsY" else k): v for k, v in kw.items()})
    return d


POSES: dict[str, dict[str, float]] = {
    "idle": dict(IDLE),
    # anim_loco_run_v01 frame a (contact: front leg stretched forward, back one bent)
    "run_contact": _p(hipsY=13.2, torso=-8, head=4, thigh_R=38, shin_R=-20, thigh_L=-32, shin_L=-45,
                      upper_arm_R=-20, forearm_R=20, hand_R=110, upper_arm_L=40, forearm_L=-25,
                      cape_0=-28, cape_1=-35),
    # frame b (passing: back shin strongly bent)
    "run_pass": _p(hipsY=14.4, torso=-8, head=4, thigh_R=5, shin_R=-55, thigh_L=5, shin_L=-10,
                   upper_arm_R=5, forearm_R=20, hand_R=110, upper_arm_L=5, forearm_L=-20, cape_0=-26, cape_1=-32),
    # anim_loco_fall_v01 (both arms raised)
    "arms_up": _p(hipsY=14, torso=-2, thigh_R=15, shin_R=-20, thigh_L=-15, shin_L=-15,
                  upper_arm_L=130, forearm_L=10, upper_arm_R=120, forearm_R=20, hand_R=80, cape_0=35, cape_1=50),
    # anim_loco_land_v01 frame 2 (crouched: knees at ~110°, the worst case for the knee)
    "crouch": _p(hipsY=8, torso=-22, head=11, thigh_R=58, shin_R=-110, thigh_L=50, shin_L=-108,
                 upper_arm_L=35, forearm_L=-10, upper_arm_R=30, forearm_R=30, hand_R=100, cape_0=14, cape_1=22),
}

# rotated arms (sword and pickaxe strikes): the shoulder is the most demanding seam (up to 205°)
ARM_POSES: dict[str, dict[str, float]] = {
    # anim_sword_slash1_v01 frame 7 (arm horizontal, forward)
    "arm_90": _p(torso=-20, head=6, upper_arm_L=-25, forearm_L=-15, upper_arm_R=106, forearm_R=4, hand_R=0,
                 cape_0=-30, cape_1=-26),
    # slash1 frame 3 (sword raised above the head)
    "arm_165": _p(torso=10, head=-4, upper_arm_L=25, upper_arm_R=165, forearm_R=20, hand_R=15, cape_0=10, cape_1=6),
    # anim_sword_slash3_v01 frame 6 (anticipation: arm way back, 205°)
    "arm_205": _p(torso=24, head=-8, upper_arm_L=55, forearm_L=-25, upper_arm_R=205, forearm_R=25, hand_R=15,
                  cape_0=25, cape_1=20),
    # backward swing of the back arm (run: L arm forward, R back)
    "arm_back": _p(torso=-8, head=4, upper_arm_R=-40, forearm_R=20, upper_arm_L=130, forearm_L=10, cape_0=-28, cape_1=-35),
}

# cape from −60° to +70° (dash, wall kick, backward fall): the cape 0 × cape 1 joint and the cape's outline
# against the torso
CAPE_POSES: dict[str, dict[str, float]] = {
    # anim_loco_dash_v01: arrow-shaped body, cape at −60° (segment 1 at −55° over it)
    "cape_m60": _p(hipsY=11, torso=-32, head=18, thigh_R=55, shin_R=-65, thigh_L=-45, shin_L=-15,
                   upper_arm_L=-70, forearm_L=-10, hand_L=0, upper_arm_R=-68, forearm_R=0, hand_R=10,
                   cape_0=-60, cape_1=-55),
    # anim_loco_walljump_v01: cape at −40°/−45°
    "cape_m40": _p(torso=-18, head=8, upper_arm_L=150, forearm_L=20, upper_arm_R=100, forearm_R=15, hand_R=45,
                   thigh_R=45, shin_R=-60, thigh_L=-40, shin_L=-35, cape_0=-40, cape_1=-45),
    # cape at +70° with segment 1 at +10° (values of the death's "fallen" frame, with the body standing)
    "cape_p70": _p(cape_0=70, cape_1=10),
}

POSE_LABELS: dict[str, str] = {"cape_m60": "cape −60° (dash)", "cape_m40": "cape −40° (wall kick)",
                               "cape_p70": "cape +70°","arm_90": "arm at 90° (strike 1)", "arm_165": "arm at 165° (strike 1, high)",
                               "arm_205": "arm at 205° (strike 3, anticipation)", "arm_back": "R arm back, L at 130°",
                               "idle": "idle", "run_contact": "run: contact", "run_pass": "run: passing",
                               "arms_up": "arms raised (fall)", "crouch": "crouching (landing)"}


# ---------------------------------------------------------------- 3/4 layout (front view, facing right)
# 3/4 character spec. The same bones and PartId as the profile, with new offsets
# and new draw order; the profile (PROFILE_*) stays intact. Facing left = mirroring (X = −1).
THREEQ_BONES: tuple[Bone, ...] = (
    Bone("hips", "", (0, 14)),
    Bone("thigh_L", "hips", (-3, 0)), Bone("shin_L", "thigh_L", (0, -7)),     # back leg
    Bone("thigh_R", "hips", (3, 0)), Bone("shin_R", "thigh_R", (0, -7)),      # front leg
    Bone("torso", "hips", (0, -1)),
    Bone("head", "torso", (0, 13)),
    Bone("upper_arm_L", "torso", (-5, 12)), Bone("forearm_L", "upper_arm_L", (0, -6)),
    Bone("hand_L", "forearm_L", (0, -6)),
    Bone("upper_arm_R", "torso", (4, 12)), Bone("forearm_R", "upper_arm_R", (0, -6)),
    Bone("hand_R", "forearm_R", (0, -6)),
    Bone("cape_0", "torso", (0, 12)), Bone("cape_1", "cape_0", (0, -12)),
    Bone("back", "torso", (0, 6)),
    Bone("weapon_L", "hand_L", (0, -1)), Bone("weapon_R", "hand_R", (0, -1)),
)

# 3/4 draw order: cape → back arm (and secondary weapon) → back leg → pelvis → torso → front
# leg → head → main weapon → front arm (the hand covers the handle). The pelvis stays behind the torso as in the
# profile (the tunic covers the pants' waist).
THREEQ_PARTS: tuple[tuple[str, str], ...] = (
    ("cape_1", "cape_1"), ("cape_0", "cape_0"), ("back", "back"),
    ("arm_up_L", "upper_arm_L"), ("arm_low_L", "forearm_L"), ("hand_L", "hand_L"), ("weapon_L", "weapon_L"),
    ("thigh_L", "thigh_L"), ("shin_L", "shin_L"), ("boot_L", "shin_L"),
    ("pelvis", "hips"), ("torso", "torso"),
    ("thigh_R", "thigh_R"), ("shin_R", "shin_R"), ("boot_R", "shin_R"),
    ("head", "head"), ("hair", "head"), ("hat", "head"),
    ("weapon_R", "weapon_R"),
    ("arm_up_R", "upper_arm_R"), ("arm_low_R", "forearm_R"), ("hand_R", "hand_R"),
)

# pivots that change in 3/4 (the rest comes from PART_SPEC): torso 18x18 (9,0), cape 0 18x16 (9,15), cape 1 18x14 (9,13)
PIVOTS34: dict[str, tuple[float, float]] = {"torso": (9.0, 0.0), "cape_0": (9.0, 15.0), "cape_1": (9.0, 13.0)}

IDLE34: dict[str, float] = {
    HIPS_Y: 14, "torso": 0, "head": 0,
    "upper_arm_L": -3, "forearm_L": 0, "hand_L": 0,      # loose arms, slightly open
    "upper_arm_R": 3, "forearm_R": 4, "hand_R": 20,      # moon sword pointing down-forward
    "thigh_L": 0, "shin_L": 0, "thigh_R": 0, "shin_R": 0,  # weight on both feet, no tilt
    "cape_0": 0, "cape_1": 0,
}


def _p34(**kw: float) -> dict[str, float]:
    d = dict(IDLE34)
    d.update({(HIPS_Y if k == "hipsY" else k): v for k, v in kw.items()})
    return d


# spec test poses (§4): idle, scissor step, strike with the arm at 90°, 165° and 205°.
# In the strikes the clip swaps torso and head for the twist variants (_b): POSE34_SWAPS.
POSES34: dict[str, dict[str, float]] = {
    "idle": dict(IDLE34),
    "step": _p34(hipsY=13.6, thigh_R=22, shin_R=-12, thigh_L=-18, shin_L=-22,
                 upper_arm_R=-14, forearm_R=10, upper_arm_L=16, forearm_L=-8),
    "strike_90": _p34(torso=-6, head=3, upper_arm_R=90, forearm_R=0, hand_R=0, upper_arm_L=-20, forearm_L=-10),
    "strike_165": _p34(torso=4, head=-2, upper_arm_R=165, forearm_R=10, hand_R=5, upper_arm_L=10),
    "strike_205": _p34(torso=8, head=-4, upper_arm_R=205, forearm_R=20, hand_R=10, upper_arm_L=20, forearm_L=-15),
}
POSE34_SWAPS: dict[str, dict[str, str]] = {p: {"torso": "torso_b", "head": "head_b"}
                                           for p in ("strike_90", "strike_165", "strike_205")}
POSE34_LABELS: dict[str, str] = {"idle": "idle", "step": "scissor step", "strike_90": "strike: arm at 90°",
                                 "strike_165": "strike: arm at 165°", "strike_205": "strike: arm at 205°"}


def sprites_for_pose(sprites: Mapping[str, Image.Image], pose_name: str,
                     swaps: Mapping[str, Mapping[str, str]] | None = None) -> dict[str, Image.Image]:
    """Swaps parts for the frame's variants (e.g. twist torso/head in the strike) when they exist."""
    out = dict(sprites)
    for part, alt in ((swaps if swaps is not None else POSE34_SWAPS).get(pose_name) or {}).items():
        if alt in sprites:
            out[part] = sprites[alt]
    return out


@dataclass(frozen=True)
class Joint:
    """Seam between two parts: the point sits at `offset` (px) in the frame of bone `bone`.
    `parent_end`/`child_end`: which end of each part touches ("top"/"bottom") to compare the width;
    None = the part has no "end" at this seam (the shoulder comes out of the middle of the torso): only the other is compared.
    `rule`: "equal" = the ends and the width at the seam stay equal to the current ones; "cover" = the child's end
    only needs to cover the parent's end (coat hem over the pelvis: the hem's silhouette may change),
    and the width becomes informational only (gaps and outline holes still count)."""
    name: str
    parent: str
    child: str
    bone: str
    offset: tuple[float, float] = (0.0, 0.0)
    parent_end: str | None = "bottom"
    child_end: str | None = "top"
    rule: str = "equal"


PROFILE_JOINTS: tuple[Joint, ...] = (
    Joint("waist", "pelvis", "torso", "torso", parent_end="top", child_end="bottom", rule="cover"),
    Joint("hip_L", "pelvis", "thigh_L", "thigh_L", parent_end="bottom"),
    Joint("hip_R", "pelvis", "thigh_R", "thigh_R", parent_end="bottom"),
    Joint("knee_L", "thigh_L", "shin_L", "shin_L"),
    Joint("knee_R", "thigh_R", "shin_R", "shin_R"),
    Joint("ankle_L", "shin_L", "boot_L", "shin_L", (0, -3)),     # top of the boot shaft
    Joint("ankle_R", "shin_R", "boot_R", "shin_R", (0, -3)),
    Joint("elbow_L", "arm_up_L", "arm_low_L", "forearm_L"),
    Joint("elbow_R", "arm_up_R", "arm_low_R", "forearm_R"),
    Joint("wrist_L", "arm_low_L", "hand_L", "hand_L"),
    Joint("wrist_R", "arm_low_R", "hand_R", "hand_R"),
    # shoulder: the raised arm hangs from the torso (x ±1, y 12); the torso has no end there
    Joint("shoulder_L", "torso", "arm_up_L", "upper_arm_L", parent_end=None),
    Joint("shoulder_R", "torso", "arm_up_R", "upper_arm_R", parent_end=None),
    # cape: segment 1 hangs 8 px below segment 0's pivot; 0 hangs from the torso (x −3, y 12)
    Joint("cape", "cape_0", "cape_1", "cape_1"),
    Joint("cape_shoulder", "torso", "cape_0", "cape_0", parent_end=None),
    # neck: the head hangs from the torso (0, 13); the neck base (y0) ends at the pivot
    Joint("neck", "torso", "head", "head", parent_end=None, child_end="bottom"),
    # back item (quiver): hangs from the torso at (−4, 6); only gaps/holes and width at the seam
    Joint("back", "torso", "back", "back", parent_end=None, child_end=None),
    # grip: the top of the weapon's handle sits at the socket (1 px below the hand's origin)
    Joint("grip_L", "hand_L", "weapon_L", "weapon_L", parent_end=None),
    Joint("grip_R", "hand_R", "weapon_R", "weapon_R", parent_end=None),
)


# ---------------------------------------------------------------- transforms

def _mat(tx: float = 0.0, ty: float = 0.0, deg: float = 0.0) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, tx], [s, c, ty], [0.0, 0.0, 1.0]])


@dataclass
class Composite:
    """Result of the assembly. `owner[i, j]` = index in `order` of the part that painted the pixel (-1 = empty)."""
    image: Image.Image
    owner: np.ndarray
    order: list[str]
    x0: float                       # world: left edge of the image
    y1: float                       # world: top edge of the image
    scale: int

    def to_pixel(self, x: float, y: float) -> tuple[int, int]:
        """World -> (column, row) of the image."""
        return int(math.floor((x - self.x0) * self.scale)), int(math.floor((self.y1 - y) * self.scale))


@dataclass
class Rig:
    bones: Sequence[Bone]
    parts: Sequence[tuple[str, str]]                     # (part, bone) in draw order
    pivots: dict[str, tuple[float, float]] = field(default_factory=dict)

    @classmethod
    def profile(cls, specs: Mapping[str, AssetSpec] | None = None) -> "Rig":
        specs = specs or default_specs()
        piv = {p: tuple(map(float, specs[s].pivot_xy())) for p, s in PART_SPEC.items()}
        return cls(PROFILE_BONES, PROFILE_PARTS, piv)

    @classmethod
    def three_quarter(cls, specs: Mapping[str, AssetSpec] | None = None) -> "Rig":
        """3/4 layout (spec-personagem-3-4.md): same bones/PartId, new offsets and draw order."""
        specs = specs or default_specs()
        piv = {p: tuple(map(float, specs[s].pivot_xy())) for p, s in PART_SPEC.items()}
        piv.update(PIVOTS34)
        return cls(THREEQ_BONES, THREEQ_PARTS, piv)

    @property
    def order(self) -> list[str]:
        return [p for p, _ in self.parts]

    def bone_of(self, part: str) -> str:
        return dict(self.parts)[part]

    # ---- bones
    def world(self, pose: Pose) -> dict[str, np.ndarray]:
        """3x3 matrix (world <- bone) of each bone. The hips use pose["hipsY"] in place of the fixed height."""
        out: dict[str, np.ndarray] = {}
        for b in self.bones:                      # parents come before children in the table
            x, y = b.pos
            if b.name == "hips" and HIPS_Y in pose:
                y = float(pose[HIPS_Y])
            local = _mat(x, y, float(pose.get(b.name, 0.0)))
            out[b.name] = local if not b.parent else out[b.parent] @ local
        return out

    def joint_point(self, joint: Joint, pose: Pose) -> tuple[float, float]:
        m = self.world(pose)[joint.bone]
        p = m @ np.array([joint.offset[0], joint.offset[1], 1.0])
        return float(p[0]), float(p[1])

    def bone_axis(self, bone: str, pose: Pose) -> tuple[float, float]:
        """Direction (unit, in the world) of the bone's "down" axis (the hanging segment)."""
        m = self.world(pose)[bone]
        v = m[:2, :2] @ np.array([0.0, -1.0])
        return float(v[0]), float(v[1])

    def part_matrix(self, part: str, pose: Pose, world: dict[str, np.ndarray] | None = None) -> np.ndarray:
        """World <- sprite (sprite coordinates with origin at the bottom left corner)."""
        w = world or self.world(pose)
        px, py = self.pivots[part]
        return w[self.bone_of(part)] @ _mat(-px, -py)

    # ---- sampling
    def sample(self, sprites: Mapping[str, Image.Image], pose: Pose, xs: np.ndarray, ys: np.ndarray
               ) -> tuple[np.ndarray, np.ndarray]:
        """RGBA color (N, 4) and owner (N,) at the world points (xs, ys)."""
        xs = np.asarray(xs, np.float64).ravel()
        ys = np.asarray(ys, np.float64).ravel()
        rgba = np.zeros((xs.size, 4), np.uint8)
        owner = np.full(xs.size, -1, np.int32)
        w = self.world(pose)
        pts = np.stack([xs, ys, np.ones_like(xs)])
        for idx, part in enumerate(self.order):
            img = sprites.get(part)
            if img is None:
                continue
            arr = np.asarray(img.convert("RGBA"))
            h, wd = arr.shape[:2]
            inv = np.linalg.inv(self.part_matrix(part, pose, w))
            sx, sy = (inv @ pts)[:2]
            col = np.floor(sx + _EPS).astype(np.int64)
            rowb = np.floor(sy + _EPS).astype(np.int64)
            ok = (col >= 0) & (col < wd) & (rowb >= 0) & (rowb < h)
            sel = np.nonzero(ok)[0]
            texel = arr[h - 1 - rowb[sel], col[sel]]
            hit = texel[:, 3] > 0
            rgba[sel[hit]] = texel[hit]
            owner[sel[hit]] = idx
        return rgba, owner

    def bounds(self, sprites: Mapping[str, Image.Image], pose: Pose, pad: int = 1) -> tuple[int, int, int, int]:
        """Integer box (x0, y0, x1, y1), in the world, containing all the parts in the pose."""
        w = self.world(pose)
        xs, ys = [], []
        for part in self.order:
            img = sprites.get(part)
            if img is None:
                continue
            m = self.part_matrix(part, pose, w)
            for cx, cy in ((0, 0), (img.width, 0), (0, img.height), (img.width, img.height)):
                p = m @ np.array([cx, cy, 1.0])
                xs.append(p[0])
                ys.append(p[1])
        return (int(math.floor(min(xs))) - pad, int(math.floor(min(ys))) - pad,
                int(math.ceil(max(xs))) + pad, int(math.ceil(max(ys))) + pad)

    def compose(self, sprites: Mapping[str, Image.Image], pose: Pose, scale: int = 1,
                bounds: tuple[int, int, int, int] | None = None) -> Composite:
        """Assembles the character. `bounds` (x0, y0, x1, y1) in the world fixes the frame (all poses aligned)."""
        x0, y0, x1, y1 = bounds or self.bounds(sprites, pose)
        W, H = (x1 - x0) * scale, (y1 - y0) * scale
        jj, ii = np.meshgrid(np.arange(W), np.arange(H))
        xs = x0 + (jj + 0.5) / scale
        ys = y1 - (ii + 0.5) / scale
        rgba, owner = self.sample(sprites, pose, xs, ys)
        img = Image.fromarray(rgba.reshape(H, W, 4), "RGBA")
        return Composite(img, owner.reshape(H, W), self.order, float(x0), float(y1), scale)


# ---------------------------------------------------------------- seam measurements

def end_extent(img: Image.Image, pivot: tuple[float, float], end: str,
               outline: str = OUTLINE_COLOR) -> dict[str, float] | None:
    """Fill row (no outline) of the part's `end` ("top"/"bottom") end: y and min/max x
    relative to the pivot (pixel edges: a pixel x occupies [x, x+1])."""
    arr = np.asarray(img.convert("RGBA"))
    oc = np.all(arr[..., :3] == hex_to_rgb(outline), axis=2)
    fill = (arr[..., 3] > 0) & ~oc
    rows = np.nonzero(fill.any(axis=1))[0]
    if rows.size == 0:
        return None
    r = int(rows[0] if end == "top" else rows[-1])
    xs = np.nonzero(fill[r])[0]
    h = arr.shape[0]
    return {"y": float(h - 1 - r - pivot[1]), "x_min": float(xs[0] - pivot[0]), "x_max": float(xs[-1] + 1 - pivot[0]),
            "width": float(xs[-1] + 1 - xs[0])}


def _border(op: np.ndarray) -> np.ndarray:
    pad = np.pad(op, 1, constant_values=False)
    nb_empty = ~pad[:-2, 1:-1] | ~pad[2:, 1:-1] | ~pad[1:-1, :-2] | ~pad[1:-1, 2:]
    return op & nb_empty


def seam_stats(comp: Composite, point: tuple[float, float], radius: int = 2,
               outline: str = OUTLINE_COLOR) -> dict[str, Any]:
    """In a (2·radius+1)² px window around the seam point (1x assembly):
    - `gaps`: empty pixels with opaque ones on both sides (left and right, or above and below): gap;
    - `outline_breaks`: silhouette edge pixels that are not the outline color (outline with holes
      or covered by the neighbor's fill)."""
    arr = np.asarray(comp.image)
    op = arr[..., 3] > 0
    oc = np.all(arr[..., :3] == hex_to_rgb(outline), axis=2) & op
    H, W = op.shape
    cx, cy = comp.to_pixel(*point)
    r0, r1 = max(cy - radius, 0), min(cy + radius + 1, H)
    c0, c1 = max(cx - radius, 0), min(cx + radius + 1, W)
    pad = np.pad(op, 1, constant_values=False)
    lr = pad[1:-1, :-2] & pad[1:-1, 2:]
    ud = pad[:-2, 1:-1] & pad[2:, 1:-1]
    gaps = ~op & (lr | ud)
    breaks = _border(op) & ~oc
    win = (slice(r0, r1), slice(c0, c1))
    gy, gx = np.nonzero(gaps[win])
    by, bx = np.nonzero(breaks[win])
    return {"gaps": int(gaps[win].sum()), "outline_breaks": int(breaks[win].sum()),
            "gap_px": [[int(c0 + x), int(r0 + y)] for y, x in zip(gy, gx)],
            "break_px": [[int(c0 + x), int(r0 + y)] for y, x in zip(by, bx)]}


def cross_width(rig: Rig, sprites: Mapping[str, Image.Image], pose: Pose, joint: Joint,
                span: float = 8.0, step: float = 0.125) -> dict[str, float]:
    """Silhouette width at the seam: samples the line perpendicular to the child part's bone, passing
    through the seam point, and measures the continuous opaque stretch that contains the point (or the nearest one).
    `center` = offset of that stretch's middle relative to the point (px, + = toward the front of the bone)."""
    px, py = rig.joint_point(joint, pose)
    ax, ay = rig.bone_axis(rig.bone_of(joint.child), pose)
    nx, ny = -ay, ax                       # perpendicular ("forward" when the bone hangs)
    ts = np.arange(-span, span + step / 2, step)
    # only the two parts of the seam: an arm, hand or the other leg passing nearby don't count
    pair = {k: v for k, v in sprites.items() if k in (joint.parent, joint.child)}
    rgba, _ = rig.sample(pair, pose, px + ts * nx, py + ts * ny)
    op = rgba[:, 3] > 0
    if not op.any():
        return {"width": 0.0, "center": 0.0}
    mid = int(np.argmin(np.abs(ts)))
    if not op[mid]:
        mid = int(np.nonzero(op)[0][np.argmin(np.abs(np.nonzero(op)[0] - mid))])
    a = b = mid
    while a > 0 and op[a - 1]:
        a -= 1
    while b < op.size - 1 and op[b + 1]:
        b += 1
    lo, hi = ts[a] - step / 2, ts[b] + step / 2
    return {"width": round(float(hi - lo), 3), "center": round(float((hi + lo) / 2), 3)}


def joint_report(rig: Rig, new: Mapping[str, Image.Image], cur: Mapping[str, Image.Image],
                 poses: Mapping[str, Pose], joints: Sequence[Joint] = PROFILE_JOINTS,
                 changed: Sequence[str] | None = None, radius: int = 2, width_tol: float = 0.25
                 ) -> list[dict[str, Any]]:
    """Joint test: compares the assembly with the new parts (`new`) and with the current ones (`cur`) in each
    pose. Only seams that touch a replaced part (`changed`; default = those that differ) are included.
    A seam passes when, in every pose: the silhouette's width and center at the seam stay within
    ≤ `width_tol` px of the current ones, and no more gaps or outline holes appear than in the current assembly;
    and the parts' ends (the fill row that touches) have the same min/max x as the current ones."""
    if changed is None:
        changed = [p for p in new if p in cur and
                   np.asarray(new[p].convert("RGBA")).tobytes() != np.asarray(cur[p].convert("RGBA")).tobytes()]
    out = []
    for j in joints:
        if j.parent not in changed and j.child not in changed:
            continue
        if any(p not in new or p not in cur for p in (j.parent, j.child)):
            continue
        ends = {}
        ends_ok = True
        for role, part, end in (("parent", j.parent, j.parent_end), ("child", j.child, j.child_end)):
            if end is None:
                continue
            en = end_extent(new[part], rig.pivots[part], end)
            ec = end_extent(cur[part], rig.pivots[part], end)
            d = {k: (en[k] - ec[k]) if en and ec else None for k in ("y", "x_min", "x_max")}
            ends[role] = {"part": part, "end": end, "new": en, "cur": ec, "delta": d}
            if j.rule == "equal":
                ends_ok &= all(v == 0 for v in d.values())
        if j.rule == "cover":
            pe = end_extent(new[j.parent], rig.pivots[j.parent], j.parent_end) if j.parent_end else None
            ce = end_extent(new[j.child], rig.pivots[j.child], j.child_end) if j.child_end else None
            ends_ok = bool(pe and ce and ce["x_min"] <= pe["x_min"] and ce["x_max"] >= pe["x_max"])
        per_pose = {}
        ok = ends_ok
        for name, pose in poses.items():
            cn, cc = rig.compose(new, pose), rig.compose(cur, pose)
            pt = rig.joint_point(j, pose)
            sn, sc = seam_stats(cn, pt, radius), seam_stats(cc, pt, radius)
            wn, wc = cross_width(rig, new, pose, j), cross_width(rig, cur, pose, j)
            dw = round(wn["width"] - wc["width"], 3)
            dc = round(wn["center"] - wc["center"], 3)
            same_w = j.rule == "cover" or (abs(dw) <= width_tol and abs(dc) <= width_tol)
            pose_ok = same_w and sn["gaps"] <= sc["gaps"] and sn["outline_breaks"] <= sc["outline_breaks"]
            ok &= pose_ok
            per_pose[name] = {"ok": pose_ok, "width_new": wn["width"], "width_cur": wc["width"], "d_width": dw,
                              "d_center": dc, "gaps_new": sn["gaps"], "gaps_cur": sc["gaps"],
                              "breaks_new": sn["outline_breaks"], "breaks_cur": sc["outline_breaks"],
                              "gap_px_new": sn["gap_px"], "break_px_new": sn["break_px"]}
        out.append({"joint": j.name, "parent": j.parent, "child": j.child, "ok": bool(ok), "ends_ok": bool(ends_ok),
                    "ends": ends, "poses": per_pose})
    return out


def report_markdown(rows: Sequence[Mapping[str, Any]]) -> str:
    lines = [tr("| seam | pose | new/current width (Δ) | Δ center | new/current gaps | new/current outline holes | ok |"),
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        for pose, s in r["poses"].items():
            lines.append(f"| {r['joint']} | {pose} | {s['width_new']:.2f}/{s['width_cur']:.2f} ({s['d_width']:+.2f}) | "
                         f"{s['d_center']:+.2f} | {s['gaps_new']}/{s['gaps_cur']} | {s['breaks_new']}/{s['breaks_cur']} | "
                         f"{tr("yes") if s['ok'] else tr("NO")} |")
    lines.append("")
    lines.append(tr("| seam | end | part | min..max x new | current | Δ |"))
    lines.append("|---|---|---|---|---|---|")
    for r in rows:
        for role, e in r["ends"].items():
            n, c = e["new"], e["cur"]
            d = e["delta"]
            lines.append(f"| {r['joint']} | {e['end']} | {e['part']} | {n['x_min']:+g}..{n['x_max']:+g} (y {n['y']:+g}) | "
                         f"{c['x_min']:+g}..{c['x_max']:+g} (y {c['y']:+g}) | "
                         f"{'0' if all(v == 0 for v in d.values()) else d} |")
    return "\n".join(lines)


def covered_outline(rig: Rig, sprites: Mapping[str, Image.Image], pose: Pose, under: str, over: str,
                    max_local_y: float | None = None, outline: str = OUTLINE_COLOR) -> dict[str, Any]:
    """How many pixels of the `under` part's outline are covered by the FILL of the `over` part in the
    1x assembly (outline covered by outline doesn't count: the line continues). `max_local_y` limits it to the
    `under` outline pixels with sprite y ≤ that value (e.g. thigh without the hip cap, y ≤ 8,
    which sits under the torso by construction). E.g.: coat hem (torso) × R thigh outline."""
    x0, y0, x1, y1 = rig.bounds(sprites, pose)
    W, H = x1 - x0, y1 - y0
    jj, ii = np.meshgrid(np.arange(W), np.arange(H))
    xs, ys = (x0 + jj + 0.5).ravel(), (y1 - ii - 0.5).ravel()
    full, owner = rig.sample(sprites, pose, xs, ys)
    alone, _ = rig.sample({under: sprites[under]}, pose, xs, ys)
    oc = np.array(hex_to_rgb(outline))
    u_out = (alone[:, 3] > 0) & np.all(alone[:, :3] == oc, axis=1)
    if max_local_y is not None:
        inv = np.linalg.inv(rig.part_matrix(under, pose))
        sy = (inv @ np.stack([xs, ys, np.ones_like(xs)]))[1]
        u_out &= np.floor(sy + _EPS) <= max_local_y
    oi = rig.order.index(over)
    cov = u_out & (owner == oi) & ~np.all(full[:, :3] == oc, axis=1)
    idx = np.nonzero(cov)[0]
    return {"under_outline_px": int(u_out.sum()), "covered_px": int(cov.sum()),
            "covered_at": [[int(x0 + i % W), int(y1 - 1 - i // W)] for i in idx[:16]]}


def visible_area(rig: Rig, sprites: Mapping[str, Image.Image], part: str, poses: Mapping[str, Pose] | Sequence[Pose],
                 ) -> dict[str, Any]:
    """Actual visible area of a part in the assembly (parts guide rule: detail that the rig covers doesn't count).

    For each opaque pixel of the sprite, takes its CENTER to the world in each pose and asks who owns the
    assembly there: if it is the part itself, the pixel is visible in that pose. Returns:
      `mask`    (H, W) bool, image rows (top = 0): visible in at least one pose;
      `always`  (H, W) bool: visible in all poses;
      `count`   (H, W) int: in how many poses;
      `rows`    {y (from the bottom): (opaque, visible in some pose)}, `hidden_rows` = rows with opaque pixels
                that never show; `ratio` = visible / opaque."""
    img = np.asarray(sprites[part].convert("RGBA"))
    h, w = img.shape[:2]
    op = img[..., 3] > 0
    rr, cc = np.nonzero(op)
    sx, sy = cc + 0.5, (h - 1 - rr) + 0.5
    pl = list(poses.values()) if isinstance(poses, Mapping) else list(poses)
    idx = rig.order.index(part)
    count = np.zeros((h, w), np.int32)
    for pose in pl:
        m = rig.part_matrix(part, pose)
        wx, wy = (m @ np.stack([sx, sy, np.ones_like(sx)]))[:2]
        _, owner = rig.sample(sprites, pose, wx, wy)
        count[rr[owner == idx], cc[owner == idx]] += 1
    mask = count > 0
    rows = {}
    for r in range(h):
        n = int(op[r].sum())
        if n:
            rows[h - 1 - r] = (n, int(mask[r].sum()))
    return {"mask": mask, "always": count == len(pl), "count": count, "rows": rows,
            "hidden_rows": sorted(y for y, (n, v) in rows.items() if v == 0),
            "ratio": round(float(mask.sum()) / max(1, int(op.sum())), 3)}


def seam_report(rig: Rig, sprites: Mapping[str, Image.Image], poses: Mapping[str, Pose],
                joints: Sequence[Joint] = PROFILE_JOINTS, radius: int = 2,
                swaps: Mapping[str, Mapping[str, str]] | None = None) -> list[dict[str, Any]]:
    """Seams of a NEW set without a reference assembly (e.g. the 3/4 view): for each present joint,
    the difference between the two parts' ends ("step", min/max x of the fill relative to the pivot; only when
    both have an end) and, in each pose (at 1x), the gaps and outline holes in the seam window.
    `swaps` = POSE34_SWAPS to swap torso/head in the strikes."""
    out = []
    for j in joints:
        if j.parent not in sprites or j.child not in sprites:
            continue
        step = None
        if j.parent_end and j.child_end:
            pe = end_extent(sprites[j.parent], rig.pivots[j.parent], j.parent_end)
            ce = end_extent(sprites[j.child], rig.pivots[j.child], j.child_end)
            if pe and ce:
                step = {"left": ce["x_min"] - pe["x_min"], "right": ce["x_max"] - pe["x_max"],
                        "parent": [pe["x_min"], pe["x_max"]], "child": [ce["x_min"], ce["x_max"]]}
        per = {}
        for name, pose in poses.items():
            sp = sprites_for_pose(sprites, name, swaps if swaps is not None else {})
            comp = rig.compose(sp, pose)
            st = seam_stats(comp, rig.joint_point(j, pose), radius)
            per[name] = {"gaps": st["gaps"], "outline_breaks": st["outline_breaks"],
                         "gap_px": st["gap_px"], "break_px": st["break_px"]}
        out.append({"joint": j.name, "parent": j.parent, "child": j.child, "step": step, "poses": per,
                    "gaps": sum(v["gaps"] for v in per.values()),
                    "outline_breaks": sum(v["outline_breaks"] for v in per.values())})
    return out
