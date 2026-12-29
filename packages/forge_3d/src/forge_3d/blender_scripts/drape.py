"""Let a cape fall over a body: cloth simulation of a pinned sheet.

args: input (npz: vertices (rows*cols, 3), rows, cols, pinned (bool per vertex), body_vertices, body_faces; Y-up),
      output (npz: vertices), frames, stiffness, distance (collision gap, m)
"""
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _runtime import empty_scene, log, main, mesh_arrays, new_mesh, progress  # noqa: E402


def run(args):
    empty_scene()
    data = np.load(args["input"])
    rows, cols = int(data["rows"]), int(data["cols"])
    i = np.arange((rows - 1) * cols).reshape(rows - 1, cols)[:, :-1].ravel()
    tri = np.concatenate([np.column_stack([i, i + 1, i + cols]), np.column_stack([i + 1, i + cols + 1, i + cols])])
    body = new_mesh("body", data["body_vertices"], data["body_faces"])
    col = body.modifiers.new("collision", "COLLISION")
    body.collision.thickness_outer = args.get("distance", 0.01)
    body.collision.cloth_friction = 3.0
    cape = new_mesh("cape", data["vertices"], tri)
    pins = cape.vertex_groups.new(name="pins")
    for v in np.nonzero(data["pinned"])[0]:
        pins.add([int(v)], 1.0, "REPLACE")
    m = cape.modifiers.new("cloth", "CLOTH")
    s, c = m.settings, m.collision_settings
    stiff = args.get("stiffness", 15.0)
    s.quality, s.mass, s.air_damping = 10, 0.3, 4.0
    s.tension_stiffness = s.compression_stiffness = s.shear_stiffness = stiff
    s.bending_stiffness = args.get("bending", 6.0)
    s.vertex_group_mass = "pins"
    c.collision_quality, c.distance_min = 4, args.get("distance", 0.01)
    c.use_self_collision = False
    scene = bpy.context.scene
    frames = args.get("frames", 70)
    scene.frame_start, scene.frame_end = 1, frames
    m.point_cache.frame_start, m.point_cache.frame_end = 1, frames
    for f in range(1, frames + 1):
        scene.frame_set(f)
        progress(f / frames)
    v, _ = mesh_arrays(cape)
    if not np.isfinite(v).all():
        raise RuntimeError("the cloth simulation blew up")
    np.savez(args["output"], vertices=v)
    log(f"cape settled in {frames} frames")
    return {"frames": frames, "modifier": col.name}


main(run)
