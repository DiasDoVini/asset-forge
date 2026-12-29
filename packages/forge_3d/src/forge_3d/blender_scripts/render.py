"""Studio renders of a GLB (Cycles, GPU when there is one): turntables, close-ups and animation poses.

args: input (glb), shots [{output, yaw, pitch, center [x, y, z] (Y-up, optional), height (framed height, optional),
      width, height_px, clip, time}], samples, gpu, background [r, g, b]
"""
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _runtime import empty_scene, main, progress  # noqa: E402


def cycles(samples, gpu):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = samples
    sc.cycles.use_denoising = True
    sc.render.use_persistent_data = True
    device = "CPU"
    if gpu:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = kind
                prefs.get_devices()
            except (TypeError, RuntimeError):
                continue
            usable = [d for d in prefs.devices if d.type == kind]
            if usable:
                for d in prefs.devices:
                    d.use = d.type == kind
                sc.cycles.device, device = "GPU", kind
                break
    return device


def studio(background):
    """A camera on a turntable with three-point area lights that scale with the framed height."""
    sc = bpy.context.scene
    world = bpy.data.worlds.new("studio")
    world.use_nodes = True
    sc.world = world
    bg = world.node_tree.nodes["Background"]
    bg.inputs[0].default_value = (*background, 1)
    bg.inputs[1].default_value = 0.85
    pivot = bpy.data.objects.new("turntable", None)
    sc.collection.objects.link(pivot)
    lights = []
    for where, power, size, color in (((-1.0, -1.4, 0.9), 62, 1.0, (1, 0.97, 0.93)), ((1.4, -1.0, 0.25), 26, 1.3, (0.88, 0.93, 1)),
                                      ((0.8, 1.3, 1.0), 70, 0.7, (0.85, 0.93, 1)), ((-1.2, 1.1, 0.5), 32, 0.7, (1, 0.93, 0.88))):
        data = bpy.data.lights.new("light", "AREA")
        data.color = color
        ob = bpy.data.objects.new("light", data)
        sc.collection.objects.link(ob)
        ob.parent = pivot
        ob.rotation_euler = (-Vector(where)).to_track_quat("-Z", "Y").to_euler()
        lights.append((ob, data, Vector(where), power, size))
    cam = bpy.data.cameras.new("camera")
    cam.lens, cam.sensor_fit, cam.sensor_height = 85, "VERTICAL", 36
    camera = bpy.data.objects.new("camera", cam)
    sc.collection.objects.link(camera)
    camera.parent = pivot
    sc.camera = camera
    return pivot, camera, lights


def scene_bounds():
    dg = bpy.context.evaluated_depsgraph_get()
    pts = [o.matrix_world @ Vector(c) for o in bpy.context.scene.objects if o.type == "MESH" and not o.hide_render
           for c in o.evaluated_get(dg).bound_box]
    a = np.array(pts)
    return a.min(0), a.max(0)


def run(args):
    empty_scene()
    bpy.ops.import_scene.gltf(filepath=args["input"], bone_heuristic="TEMPERANCE")
    # the importer draws bones with an icosphere object, which is not part of the model
    for o in list(bpy.data.objects):
        if o.type == "MESH" and any(c.name.startswith("glTF_not_exported") for c in o.users_collection):
            o.hide_render = True
    sc = bpy.context.scene
    device = cycles(args.get("samples", 32), args.get("gpu", True))
    sc.view_settings.view_transform = "Khronos PBR Neutral"
    pivot, camera, lights = studio(args.get("background", [0.62, 0.64, 0.68]))
    rig = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if rig is not None and rig.animation_data:
        for t in rig.animation_data.nla_tracks:
            t.mute = True
        rig.animation_data.action = None
    rest_lo, rest_hi = scene_bounds()
    fps = sc.render.fps
    shots = args["shots"]
    for i, s in enumerate(shots):
        if rig is not None:
            for b in rig.pose.bones:
                b.matrix_basis.identity()
            clip = s.get("clip")
            action = clip and next((a for a in bpy.data.actions if a.name == clip or a.name.startswith(clip + "_")), None)
            if clip and action is None:
                raise ValueError(f"animation not found: {clip}")
            if rig.animation_data:
                rig.animation_data.action = action
                if action is not None and getattr(action, "slots", None) and rig.animation_data.action_slot is None:
                    rig.animation_data.action_slot = action.slots[0]
            if action is not None:
                frame = s.get("time", 0) * fps
                sc.frame_set(int(frame), subframe=frame % 1)
        bpy.context.view_layer.update()
        lo, hi = scene_bounds() if s.get("clip") else (rest_lo, rest_hi)
        center = (lo + hi) / 2
        if s.get("center"):
            x, y, z = s["center"]
            center = np.array([x, -z, y])
        w, h = s.get("width", 640), s.get("height_px", 900)
        framed = s.get("height") or 1.08 * max(hi[2] - lo[2], float(np.hypot(hi[0] - lo[0], hi[1] - lo[1])) * h / w)
        pivot.location = center
        pivot.rotation_euler = (0, 0, math.radians(s.get("yaw", 0)))
        for ob, data, where, power, size in lights:
            ob.location, data.energy, data.size = where * framed, power * framed ** 2, size * framed
        dist, pitch = framed * 85 / 36, math.radians(s.get("pitch", 0))
        camera.location = (0, -dist * math.cos(pitch), dist * math.sin(pitch))
        camera.rotation_euler = (math.pi / 2 - pitch, 0, 0)
        camera.data.clip_end = dist * 20
        sc.render.resolution_x, sc.render.resolution_y = w, h
        sc.render.filepath = s["output"]
        bpy.ops.render.render(write_still=True)
        progress((i + 1) / len(shots))
    return {"device": device, "shots": len(shots), "clips": [a.name for a in bpy.data.actions]}


main(run)
