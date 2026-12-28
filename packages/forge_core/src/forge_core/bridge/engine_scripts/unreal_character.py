"""Runs INSIDE Unreal (loaded by unreal_import.py): makes an imported character playable.

Creates, next to the character: a speed blend space, an Animation Blueprint (locomotion + in the air) and a Character
Blueprint for third person and/or VR. Input actions are shared by every character and live in /Game/AssetForge/_Shared.
Everything is created once: from then on these assets belong to the user and a new send leaves them alone.

Graphs are written with the text form of Blueprints that ships with Unreal 5.9 (Toolsets plugin, experimental). In older
engines the Blueprint is still created with its components and an idle animation, and a warning says what is missing.
"""
import math
import re

import unreal

eal = unreal.EditorAssetLibrary
tools = unreal.AssetToolsHelpers.get_asset_tools()
INPUT = "/Game/AssetForge/_Shared/Input"
SKIP = re.compile(r"crouch|crawl|sword|pistol|gun|rifle|aim|left|right|back|bwd|strafe|start|stop|formal|carry|turn|swim|zombie|"
                  r"hit|death|attack|talk|torch|sit|push|drive|land|roll|climb|_[lr]$", re.I)


# ---------------------------------------------------------------- small helpers

def obj(path):
    """Object path as the graph text wants it: "/Game/A/B.B"."""
    p = path if isinstance(path, str) else path.get_path_name()
    return '"{}"'.format(p if "." in p.split("/")[-1] else "{0}.{1}".format(p, p.split("/")[-1]))


def dsl(kind):
    """The text editor of Animation Blueprints ("anim") or Blueprints ("bp"); None in engines without it."""
    cls = getattr(unreal, {"anim": "AnimBlueprintDslToolset", "bp": "BlueprintDslToolset"}[kind], None)
    return cls.get_default_object() if cls else None


def write_graph(s, kind, asset, text):
    res = dsl(kind).call_method("Write", (asset.get_path_name(), text))
    for w in res.get_editor_property("warnings"):
        if "omitted" not in str(w).lower() and "kept" not in str(w).lower():
            s.note("graph of {}: {}".format(asset.get_name(), w))


def pick(clips, *words):
    """Best clip for a word: the shortest name that has it and nothing that changes its meaning."""
    for w in words:
        names = [n for n in clips if re.search(w, n, re.I) and not SKIP.search(n)]
        if names:
            return clips[min(names, key=len)]
    return None


def component_pose(seq, bone, t):
    """Location of a bone relative to the character at time t."""
    lib = unreal.AnimationLibrary
    path = [str(b) for b in lib.find_bone_path_to_root(seq, bone)]
    if bone not in path:
        path.insert(0, bone)
    x = lib.get_bone_pose_for_time(seq, path[0], t, False)
    for b in path[1:]:
        x = x.multiply(lib.get_bone_pose_for_time(seq, b, t, False))
    return x.translation


def ground_speed(seq, feet, height):
    """Speed at which the feet do not slide, measured from the foot that is on the ground."""
    try:
        length = seq.get_play_length()
        n = 40
        dt = length / n
        speeds = []
        for foot in feet:
            pts = [component_pose(seq, foot, i * dt) for i in range(n)]
            low = min(p.z for p in pts)
            for i in range(n - 1):
                a, b = pts[i], pts[i + 1]
                if max(a.z, b.z) - low < 0.02 * height:
                    speeds.append(math.hypot(b.x - a.x, b.y - a.y) / dt)
        speeds.sort()
        return speeds[len(speeds) // 2] if len(speeds) >= 4 else None
    except Exception as e:
        unreal.log("Asset Forge: speed of {} not measured ({})".format(seq.get_name(), e))
        return None


def foot_bones(mesh):
    names = bone_names(mesh)
    pairs = (("foot_l", "foot_r", "ball_l"), ("LeftFoot", "RightFoot", "LeftToeBase"), ("mixamorig:LeftFoot", "mixamorig:RightFoot", "mixamorig:LeftToeBase"))
    for l, r, toe in pairs:
        if l in names and r in names:
            return [l, r], toe if toe in names else None
    return [], None


def bone_names(mesh):
    try:
        c = unreal.SkeletonModifier()
        c.set_skeletal_mesh(mesh)
        return [str(b) for b in c.get_all_bone_names()]
    except Exception:
        return []


def facing_yaw(seq, mesh):
    """Yaw that turns the mesh to Unreal's forward (+X), read from the direction of the toes."""
    feet, toe = foot_bones(mesh)
    if seq is None or toe is None:
        return -90.0
    try:
        a, b = component_pose(seq, feet[0], 0.0), component_pose(seq, toe, 0.0)
        return -90.0 * round(math.degrees(math.atan2(b.y - a.y, b.x - a.x)) / 90.0)
    except Exception:
        return -90.0


# ---------------------------------------------------------------- blend space and animation blueprint

def blend_space(s, folder, base, mesh, skeleton, clips, height):
    """1D blend by speed. Returns (asset, {walk, run, sprint} speeds)."""
    path = s.claim("{}/BS_{}_Locomotion".format(folder, base))
    idle = pick(clips, r"^idle(_loop)?$", "idle")
    parts = [("walk", pick(clips, "walk"), 140), ("run", pick(clips, "jog", "run"), 350), ("sprint", pick(clips, "sprint"), 560)]
    feet, toe = foot_bones(mesh)
    if toe:                                      # the toes stay on the ground longer than the ankle
        feet = [toe, toe.replace("Left", "Right") if "Left" in toe else "ball_r"]
    speeds, last, samples = {}, 0.0, []
    for name, seq, usual in parts:
        if seq is None:
            continue
        v = ground_speed(seq, feet, height) or usual * height / 180.0
        v = max(v, last * 1.35)                  # the axis needs growing values
        speeds[name] = last = round(v)
        samples.append((seq, float(speeds[name])))
    if idle is None or not samples:
        s.warn("no idle/walk/run animation was recognised: the Blueprint was created without locomotion")
        return None, speeds, idle
    if eal.does_asset_exist(path):
        return s.own(eal.load_asset(path), "blend_space"), speeds, idle
    f = unreal.BlendSpaceFactory1D()
    f.set_editor_property("target_skeleton", skeleton)
    bs = tools.create_asset(path.split("/")[-1], folder, unreal.BlendSpace1D, f)
    c = bs.get_controller()
    axis = unreal.BlendParameter()
    axis.set_editor_property("display_name", "Speed")
    axis.set_editor_property("min", 0.0)
    axis.set_editor_property("max", samples[-1][1])
    axis.set_editor_property("grid_num", 8)
    c.set_axis_parameter(0, axis)
    for seq, x in [(idle, 0.0), *samples]:
        c.add_animation_sample(seq, unreal.Vector(x, 0, 0))
    return s.own(bs, "blend_space"), speeds, idle


def _anim_text(bs, air, hands):
    out = ["(animgraph `AnimGraph`", "  (bind Loco (`StateMachine` :`Machine` `Locomotion`))"]
    pose = "Loco"
    if hands:
        out.append("  (bind ToComponent (`LocalToComponentSpace` :`LocalPose` Loco))")
        pose = "ToComponent"
        for side, bone, elbow in hands:
            out.append(("  (bind Arm{0} (`TwoBoneIK` :`ComponentPose` {1} :`IKBone` (struct :`BoneName` \"{2}\") :`EffectorLocationSpace` "
                        "\"BCS_WorldSpace\" :`EffectorLocation` (`self.{0}Hand`) :`JointTargetLocationSpace` \"BCS_ComponentSpace\" "
                        ":`JointTargetLocation` ({3} {4} {5}) :`bAllowStretching` true :`StartStretchRatio` 1.0 :`MaxStretchScale` 1.8 :`Alpha` (`self.HandAlpha`)))").format(side, pose, bone, *elbow))
            pose = "Arm" + side
        out.append("  (bind ToLocal (`ComponentToLocalSpace` :`ComponentPose` {}))".format(pose))
        pose = "ToLocal"
    out.append("  (bind Output (`Root` :`Result` {})))".format(pose))
    out += ["(statemachine `Locomotion`", "  (entry `Ground`)", "  (state `Ground`",
            "    (bind Blend (`BlendSpacePlayer` :`BlendSpace` {} :`X` (`KismetMathLibrary.VSizeXY` "
            "(`PropertyAccess|TryGetPawnOwner.GetVelocity`))))".format(obj(bs)),
            "    (bind Out (`StateResult` :`Result` Blend)))"]
    if air:
        out += ["  (state `Air`", "    (bind Clip (`SequencePlayer` :`Sequence` {}))".format(obj(air)),
                "    (bind Out (`StateResult` :`Result` Clip)))",
                "  (transition `Ground` `Air` :`CrossfadeDuration` 0.15 (rule (`self.InAir`)))",
                "  (transition `Air` `Ground` :`CrossfadeDuration` 0.2 (rule (not (`self.InAir`))))"]
    return "\n".join(out) + ")"


ANIM_EVENTS = """(event `self.BlueprintUpdateAnimation`
  (bind _pawn (cast `Character` (`AnimInstance.TryGetPawnOwner`)))
  (set `self.InAir` (`NavMovementComponent.IsFalling` (`Character.CharacterMovement` _pawn))))"""


def anim_blueprint(s, folder, base, mesh, skeleton, bs, air, hands=None):
    name = "ABP_{}{}".format(base, "_VR" if hands else "")
    path = s.claim(folder + "/" + name)
    if eal.does_asset_exist(path):
        return s.own(eal.load_asset(path), "anim_blueprint")
    if bs is None or dsl("anim") is None or dsl("bp") is None:
        return None
    f = unreal.AnimBlueprintFactory()
    f.set_editor_property("target_skeleton", skeleton)
    f.set_editor_property("parent_class", unreal.AnimInstance)
    try:
        f.set_editor_property("preview_skeletal_mesh", mesh)
    except Exception:
        pass
    abp = tools.create_asset(name, folder, unreal.AnimBlueprint, f)
    try:
        lib = unreal.BlueprintEditorLibrary
        lib.add_member_variable(abp, "InAir", lib.get_basic_type_by_name("bool"))
        if hands:
            for side in ("Left", "Right"):
                lib.add_member_variable(abp, side + "Hand", lib.get_struct_type(unreal.Vector.static_struct()))
            lib.add_member_variable(abp, "HandAlpha", lib.get_basic_type_by_name("real"))
            for var in ("LeftHand", "RightHand", "HandAlpha"):
                lib.set_blueprint_variable_instance_editable(abp, var, True)
        lib.compile_blueprint(abp)
        write_graph(s, "bp", abp, ANIM_EVENTS)
        write_graph(s, "anim", abp, _anim_text(bs, air, hands))
        lib.compile_blueprint(abp)
    except Exception:
        eal.delete_asset(path)
        raise
    return s.own(abp, "anim_blueprint")


# ---------------------------------------------------------------- input

def key(name):
    k = unreal.Key()
    k.set_editor_property("key_name", name)
    return k


def _action(s, name, value):
    path = s.claim(INPUT + "/" + name)
    if eal.does_asset_exist(path):
        return eal.load_asset(path)
    factory = getattr(unreal, "InputAction_Factory", None)
    a = tools.create_asset(name, INPUT, unreal.InputAction, factory() if factory else None)
    a.set_editor_property("value_type", getattr(unreal.InputActionValueType, value))
    return s.own(a, "input")


def _context(s, name, rows):
    """rows = [(action, key, [modifier, ...])]; modifiers: "negate", "swizzle"."""
    path = s.claim(INPUT + "/" + name)
    if eal.does_asset_exist(path):
        return eal.load_asset(path)
    factory = getattr(unreal, "InputMappingContext_Factory", None)
    c = tools.create_asset(name, INPUT, unreal.InputMappingContext, factory() if factory else None)
    for action, k, _ in rows:
        c.map_key(action, key(k))
    if any(m for _, _, m in rows):
        try:
            data = c.get_editor_property("default_key_mappings")
        except Exception:
            data = c
        maps = data.get_editor_property("mappings")
        for i, (_, _, mods) in enumerate(rows):
            made = [unreal.new_object({"negate": unreal.InputModifierNegate, "swizzle": unreal.InputModifierSwizzleAxis}[m], c) for m in mods]
            if made:
                m = maps[i]
                m.set_editor_property("modifiers", made)
                maps[i] = m
        data.set_editor_property("mappings", maps)
        if data is not c:
            c.set_editor_property("default_key_mappings", data)
    return s.own(c, "input")


def input_third_person(s):
    move, look = _action(s, "IA_AF_Move", "AXIS2D"), _action(s, "IA_AF_Look", "AXIS2D")
    jump, sprint = _action(s, "IA_AF_Jump", "BOOLEAN"), _action(s, "IA_AF_Sprint", "BOOLEAN")
    imc = _context(s, "IMC_AF_ThirdPerson", [
        (move, "W", ["swizzle"]), (move, "S", ["negate", "swizzle"]), (move, "D", []), (move, "A", ["negate"]),
        (move, "Up", ["swizzle"]), (move, "Down", ["negate", "swizzle"]), (move, "Right", []), (move, "Left", ["negate"]),
        (move, "Gamepad_Left2D", []), (look, "Mouse2D", []), (look, "Gamepad_Right2D", []),
        (jump, "SpaceBar", []), (jump, "Gamepad_FaceButton_Bottom", []), (sprint, "LeftShift", []), (sprint, "Gamepad_LeftThumbstick", [])])
    return imc


def input_vr(s):
    move, turn, jump = _action(s, "IA_AF_Move", "AXIS2D"), _action(s, "IA_AF_VR_Turn", "AXIS2D"), _action(s, "IA_AF_Jump", "BOOLEAN")
    rows = []
    for dev in ("OculusTouch", "ValveIndex", "MixedReality"):
        rows += [(move, dev + "_Left_Thumbstick_2D", []), (turn, dev + "_Right_Thumbstick_2D", [])]
    rows += [(jump, "OculusTouch_Right_A_Click", []), (jump, "ValveIndex_Right_A_Click", [])]
    return _context(s, "IMC_AF_VR", rows)


# ---------------------------------------------------------------- character blueprints

class Parts:
    """Adds components to a Blueprint and gives access to their default values."""

    def __init__(self, bp):
        self.bp = bp
        self.sub = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
        self.lib = unreal.SubobjectDataBlueprintFunctionLibrary

    def handles(self):
        return self.sub.k2_gather_subobject_data_for_blueprint(self.bp)

    def get(self, cls):
        for h in self.handles():
            o = self.lib.get_object(self.lib.get_data(h))
            if isinstance(o, cls):
                return h, o
        raise RuntimeError("the Blueprint has no {}".format(cls))

    def add(self, cls, name, parent):
        p = unreal.AddNewSubobjectParams()
        p.set_editor_property("parent_handle", parent)
        p.set_editor_property("new_class", cls)
        p.set_editor_property("blueprint_context", self.bp)
        h, why = self.sub.add_new_subobject(p)
        if not self.lib.is_handle_valid(h):
            raise RuntimeError("could not add {}: {}".format(name, why))
        self.sub.rename_subobject(h, name)
        return h, self.lib.get_object(self.lib.get_data(h))


def _character(s, folder, name, mesh, abp, idle, height, min_z, yaw, speeds):
    f = unreal.BlueprintFactory()
    f.set_editor_property("parent_class", unreal.Character)
    bp = tools.create_asset(name, folder, unreal.Blueprint, f)
    parts = Parts(bp)
    half, radius = height / 2.0, max(8.0, min(0.19 * height, 60.0))
    cap_h, cap = parts.get(unreal.CapsuleComponent)
    cap.set_editor_property("capsule_half_height", half)
    cap.set_editor_property("capsule_radius", min(radius, half))
    _, m = parts.get(unreal.SkeletalMeshComponent)
    m.set_editor_property("skeletal_mesh_asset", mesh)
    m.set_editor_property("relative_location", unreal.Vector(0, 0, -half - min_z))
    m.set_editor_property("relative_rotation", unreal.Rotator(roll=0, pitch=0, yaw=yaw))
    if abp:
        m.set_editor_property("animation_mode", unreal.AnimationMode.ANIMATION_BLUEPRINT)
        m.set_editor_property("anim_class", abp.generated_class())
    elif idle:
        m.set_editor_property("animation_mode", unreal.AnimationMode.ANIMATION_SINGLE_NODE)
        play = m.get_editor_property("animation_data")
        play.set_editor_property("anim_to_play", idle)
        m.set_editor_property("animation_data", play)
    _, move = parts.get(unreal.CharacterMovementComponent)
    move.set_editor_property("max_walk_speed", float(speeds.get("run") or speeds.get("walk") or 350))
    move.set_editor_property("jump_z_velocity", 420.0 * math.sqrt(height / 180.0))
    move.set_editor_property("air_control", 0.35)
    return bp, parts, cap_h, half


def _cdo(bp):
    return unreal.get_default_object(bp.generated_class())


START = """(event `self.ReceiveBeginPlay`
  (bind _pc (cast `PlayerController` (`Pawn.GetController`)))
  (`EnhancedInputSubsystemInterface.AddMappingContext` :`self` (pcsubsystem `EnhancedInputLocalPlayerSubsystem` _pc)
    :`MappingContext` {imc} :`Priority` 0){extra})
"""


def third_person(s, folder, base, mesh, abp, idle, height, min_z, yaw, speeds):
    name = "BP_" + base
    path = s.claim(folder + "/" + name)
    if eal.does_asset_exist(path):
        return s.own(eal.load_asset(path), "blueprint")
    imc = s.shared(input_third_person, s)
    bp, parts, cap, half = _character(s, folder, name, mesh, abp, idle, height, min_z, yaw, speeds)
    try:
        arm_h, arm = parts.add(unreal.SpringArmComponent, "CameraBoom", cap)
        arm.set_editor_property("target_arm_length", 2.0 * height)
        arm.set_editor_property("relative_location", unreal.Vector(0, 0, half * 0.7))
        arm.set_editor_property("use_pawn_control_rotation", True)
        _, cam = parts.add(unreal.CameraComponent, "FollowCamera", arm_h)
        cam.set_editor_property("use_pawn_control_rotation", False)
        _, move = parts.get(unreal.CharacterMovementComponent)
        move.set_editor_property("orient_rotation_to_movement", True)
        move.set_editor_property("rotation_rate", unreal.Rotator(roll=0, pitch=0, yaw=540))
        unreal.BlueprintEditorLibrary.compile_blueprint(bp)
        _cdo(bp).set_editor_property("use_controller_rotation_yaw", False)
        if dsl("bp"):
            run, sprint = float(speeds.get("run") or speeds.get("walk") or 350), float(speeds.get("sprint") or 0)
            text = START.format(imc=obj(imc), extra="") + """
(event `EnhancedInput|{i}/IA_AF_Move`
  (params (ActionValue))
  (:`Triggered`
    (bind (_mx _my) (`KismetMathLibrary.BreakVector2D` ActionValue))
    (bind _yaw (`KismetMathLibrary.MakeRotator` 0.0 0.0 (.yaw (`Pawn.GetControlRotation`))))
    (`Pawn.AddMovementInput` (`KismetMathLibrary.GetForwardVector` _yaw) _my)
    (`Pawn.AddMovementInput` (`KismetMathLibrary.GetRightVector` _yaw) _mx)))

(event `EnhancedInput|{i}/IA_AF_Look`
  (params (ActionValue))
  (:`Triggered`
    (bind (_lx _ly) (`KismetMathLibrary.BreakVector2D` ActionValue))
    (`Pawn.AddControllerYawInput` _lx)
    (`Pawn.AddControllerPitchInput` (- _ly))))

(event `EnhancedInput|{i}/IA_AF_Jump`
  (:`Started` (`Character.Jump`))
  (:`Completed` (`Character.StopJumping`)))
""".format(i=INPUT)
            if sprint > run:
                text += """
(event `EnhancedInput|{i}/IA_AF_Sprint`
  (:`Started` (set `CharacterMovementComponent.MaxWalkSpeed` (`self.CharacterMovement`) {a}))
  (:`Completed` (set `CharacterMovementComponent.MaxWalkSpeed` (`self.CharacterMovement`) {b})))
""".format(i=INPUT, a=sprint, b=run)
            write_graph(s, "bp", bp, text)
        else:
            s.warn("this Unreal version cannot receive graphs from a script: connect the input of {} by hand".format(name))
        unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    except Exception:
        eal.delete_asset(path)
        raise
    return s.own(bp, "blueprint")


HANDS = (("Left", ("hand_l", "LeftHand", "mixamorig:LeftHand")), ("Right", ("hand_r", "RightHand", "mixamorig:RightHand")))
HEAD = ("Head", "head", "mixamorig:Head")


def vr(s, folder, base, mesh, skeleton, bs, air, idle, height, min_z, yaw, speeds):
    name = "BP_{}_VR".format(base)
    path = s.claim(folder + "/" + name)
    if eal.does_asset_exist(path):
        return s.own(eal.load_asset(path), "blueprint")
    names = bone_names(mesh)
    hands = []
    back = math.radians(-yaw + 180.0)            # elbows point down and back
    for side, options in HANDS:
        bone = next((b for b in options if b in names), None)
        if bone:
            hands.append((side, bone, (round(math.cos(back) * height, 1), round(math.sin(back) * height, 1), round(height * 0.3, 1))))
    abp = anim_blueprint(s, folder, base, mesh, skeleton, bs, air, hands if len(hands) == 2 else None) if len(hands) == 2 else None
    imc = s.shared(input_vr, s)
    walk = {"run": speeds.get("walk") or 140}    # running speed in VR makes people sick
    bp, parts, cap, half = _character(s, folder, name, mesh, abp, idle, height, min_z, yaw, walk)
    try:
        origin_h, origin = parts.add(unreal.SceneComponent, "VROrigin", cap)
        origin.set_editor_property("relative_location", unreal.Vector(0, 0, -half))
        _, cam = parts.add(unreal.CameraComponent, "Camera", origin_h)
        cam.set_editor_property("lock_to_hmd", True)
        cam.set_editor_property("relative_location", unreal.Vector(0, 0, round(0.93 * height, 1)))     # only seen without a headset
        for side in ("Left", "Right"):
            _, c = parts.add(unreal.MotionControllerComponent, side + "Controller", origin_h)
            c.set_editor_property("motion_source", side + "Grip")
        _, body = parts.get(unreal.SkeletalMeshComponent)
        body.set_editor_property("absolute_rotation", True)       # the body follows the headset, not the capsule
        unreal.BlueprintEditorLibrary.compile_blueprint(bp)
        cdo = _cdo(bp)
        cdo.set_editor_property("use_controller_rotation_yaw", False)
        if dsl("bp"):
            head = next((b for b in HEAD if b in names), None)
            extra = "\n  (`HeadMountedDisplayFunctionLibrary.SetTrackingOrigin` \"LocalFloor\")"
            if head:
                extra += "\n  (`SkinnedMeshComponent.HideBoneByName` :`self` (`self.Mesh`) :`BoneName` \"{}\" :`PhysBodyOption` \"PBO_None\")".format(head)
            text = START.format(imc=obj(imc), extra=extra)
            reach = ""
            if abp:
                reach = """
  (bind _anim (cast `{abp}` (`SkeletalMeshComponent.GetAnimInstance` (`self.Mesh`))))
  (set `{abp}.LeftHand` _anim (`SceneComponent.K2_GetComponentLocation` (`self.LeftController`)))
  (set `{abp}.RightHand` _anim (`SceneComponent.K2_GetComponentLocation` (`self.RightController`)))
  (set `{abp}.HandAlpha` _anim (select `bool` (`MotionControllerComponent.IsTracked` (`self.RightController`)) :`true` 1.0 :`false` 0.0))""".format(
                    abp=abp.get_path_name().split(".")[0])
            text += """
(event `self.ReceiveTick`
  (bind _cam (`SceneComponent.K2_GetComponentLocation` (`self.Camera`)))
  (bind _view (`KismetMathLibrary.MakeRotator` 0.0 0.0 (.yaw (`SceneComponent.K2_GetComponentRotation` (`self.Camera`)))))
  (bind _foot (`SceneComponent.K2_GetComponentLocation` (`self.VROrigin`)))
  (bind _behind (- _cam (* (`KismetMathLibrary.GetForwardVector` _view) {back})))
  (`SceneComponent.K2_SetWorldLocationAndRotation` :`self` (`self.Mesh`)
    :`NewLocation` (`KismetMathLibrary.MakeVector` (.x _behind) (.y _behind) (- (.z _foot) {min_z}))
    :`NewRotation` (`KismetMathLibrary.MakeRotator` 0.0 0.0 (+ (.yaw _view) {yaw}))){reach})

(event `EnhancedInput|{i}/IA_AF_Move`
  (params (ActionValue))
  (:`Triggered`
    (bind (_mx _my) (`KismetMathLibrary.BreakVector2D` ActionValue))
    (bind _dir (`KismetMathLibrary.MakeRotator` 0.0 0.0 (.yaw (`SceneComponent.K2_GetComponentRotation` (`self.Camera`)))))
    (`Pawn.AddMovementInput` (`KismetMathLibrary.GetForwardVector` _dir) _my)
    (`Pawn.AddMovementInput` (`KismetMathLibrary.GetRightVector` _dir) _mx)))

(event `EnhancedInput|{i}/IA_AF_VR_Turn`
  (params (ActionValue))
  (:`Triggered`
    (bind (_tx _ty) (`KismetMathLibrary.BreakVector2D` ActionValue))
    (if (> (`KismetMathLibrary.Abs` _tx) 0.7)
      (if (`self.CanTurn`)
        (set `self.CanTurn` false)
        (`SceneComponent.K2_AddWorldRotation` :`self` (`self.VROrigin`)
          :`DeltaRotation` (`KismetMathLibrary.MakeRotator` 0.0 0.0 (* (`KismetMathLibrary.SignOfFloat` _tx) 45.0))))
      (else (set `self.CanTurn` true))))
  (:`Completed` (set `self.CanTurn` true)))

(event `EnhancedInput|{i}/IA_AF_Jump`
  (:`Started` (`Character.Jump`))
  (:`Completed` (`Character.StopJumping`)))
""".format(i=INPUT, back=round(0.08 * height, 1), min_z=round(min_z, 2), yaw=yaw, reach=reach)
            lib = unreal.BlueprintEditorLibrary
            lib.add_member_variable(bp, "CanTurn", lib.get_basic_type_by_name("bool"))
            lib.compile_blueprint(bp)
            write_graph(s, "bp", bp, text)
        else:
            s.warn("this Unreal version cannot receive graphs from a script: connect the input of {} by hand".format(name))
        unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    except Exception:
        eal.delete_asset(path)
        raise
    return s.own(bp, "blueprint")


def build(s, item, folder, base, mesh, skeleton, clips, starter):
    b = mesh.get_bounds()
    height, min_z = b.box_extent.z * 2.0, b.origin.z - b.box_extent.z
    air = pick(clips, r"jump.*loop", r"fall", r"in_?air", r"^jump$")
    bs, speeds, idle = blend_space(s, folder, base, mesh, skeleton, clips, height)
    yaw = facing_yaw(idle or next(iter(clips.values()), None), mesh)
    item.setdefault("facts", {}).update(height_cm=round(height, 1), speeds=speeds, facing_yaw=yaw)
    if starter in ("third_person", "both"):
        abp = anim_blueprint(s, folder, base, mesh, skeleton, bs, air)
        third_person(s, folder, base, mesh, abp, idle, height, min_z, yaw, speeds)
    if starter in ("vr", "both") and not hasattr(unreal, "HeadMountedDisplayFunctionLibrary"):
        s.warn("VR character not created: turn on the OpenXR plugin in this project and send again")
    elif starter in ("vr", "both"):
        vr(s, folder, base, mesh, skeleton, bs, air, idle, height, min_z, yaw, speeds)
        s.warn("VR: add IMC_AF_VR in Project Settings > Enhanced Input > Default Mapping Contexts, or OpenXR will not see the controllers")
