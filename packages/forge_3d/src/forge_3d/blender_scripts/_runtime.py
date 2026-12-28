"""Shared by the scripts that run inside Blender: JSON arguments in, JSON result out, axis conversion, material helpers.

Asset Forge meshes are Y-up facing +Z (glTF); Blender is Z-up facing -Y.
"""
import json
import sys
import traceback

import bpy
import numpy as np


def log(message):
    print(f"FORGE_LOG {message}", flush=True)


def progress(value):
    print(f"FORGE_PROGRESS {value:.4f}", flush=True)


def main(fn):
    job, out = sys.argv[sys.argv.index("--") + 1:][:2]
    try:
        with open(job, encoding="utf-8") as f:
            args = json.load(f)
        payload = {"result": fn(args) or {}}
    except Exception as e:
        where = traceback.extract_tb(e.__traceback__)[-1]
        payload = {"error": f"{type(e).__name__}: {e} ({where.filename.replace(chr(92), '/').split('/')[-1]}:{where.lineno})"}
        traceback.print_exc()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f)


def empty_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def to_blender(v):
    v = np.asarray(v, dtype=np.float64).reshape(-1, 3)
    return np.column_stack([v[:, 0], -v[:, 2], v[:, 1]])


def to_gltf(v):
    v = np.asarray(v, dtype=np.float64).reshape(-1, 3)
    return np.column_stack([v[:, 0], v[:, 2], -v[:, 1]])


def new_mesh(name, vertices, faces):
    """Object from Y-up vertices and triangles."""
    me = bpy.data.meshes.new(name)
    v = to_blender(vertices).astype(np.float32)
    f = np.asarray(faces, dtype=np.int32)
    me.vertices.add(len(v))
    me.vertices.foreach_set("co", v.ravel())
    me.loops.add(f.size)
    me.loops.foreach_set("vertex_index", f.ravel())
    me.polygons.add(len(f))
    me.polygons.foreach_set("loop_start", np.arange(0, f.size, 3, dtype=np.int32))
    me.update(calc_edges=True)
    me.validate()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mesh_arrays(ob, evaluated=True):
    """(Y-up vertices, triangles) of an object, modifiers applied."""
    src = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()) if evaluated else ob
    me = src.to_mesh()
    me.calc_loop_triangles()
    v = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", v)
    t = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", t)
    mw = np.array(ob.matrix_world)
    co = v.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    src.to_mesh_clear()
    return to_gltf(co), t.reshape(-1, 3)


def select_only(*obs):
    bpy.ops.object.select_all(action="DESELECT")
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[-1]
