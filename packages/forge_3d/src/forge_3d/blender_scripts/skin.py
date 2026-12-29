"""Bone-heat skin weights computed on a watertight copy of a body.

Generated bodies are made of open, overlapping shells (trousers, jacket, a cut neck), where automatic weights fail or
leave whole pieces behind. A voxel remesh of everything together gives one closed surface; the weights are solved there
and the caller carries them over to the detailed meshes.

args: input (npz: vertices, faces, heads (B, 3), tails (B, 3); Y-up), names, parents, output (npz: vertices, weights
      (V, B)), voxels (sizes to try, as fractions of the height)
"""
import os
import sys

import bmesh
import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _runtime import empty_scene, log, main, mesh_arrays, new_mesh, select_only, to_blender  # noqa: E402


def close_holes(ob):
    """The remesher drops shells that are open: cap them first."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    size = max(ob.dimensions)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4 * size)
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=0)
    bm.to_mesh(ob.data)
    bm.free()


def remesh(ob, voxel):
    m = ob.modifiers.new("remesh", "REMESH")
    m.mode, m.voxel_size, m.use_remove_disconnected = "VOXEL", voxel, False
    v, f = mesh_arrays(ob)
    bpy.data.objects.remove(ob)
    return v, f


def drop_specks(ob, share):
    """Loose crumbs get no heat; the big shells all stay."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    seen, kill = set(), []
    for start in bm.verts:
        if start in seen:
            continue
        stack, island = [start], []
        seen.add(start)
        while stack:
            v = stack.pop()
            island.append(v)
            for e in v.link_edges:
                o = e.other_vert(v)
                if o not in seen:
                    seen.add(o)
                    stack.append(o)
        if len(island) < share * len(bm.verts):
            kill += island
    bmesh.ops.delete(bm, geom=kill, context="VERTS")
    bm.to_mesh(ob.data)
    bm.free()


def run(args):
    """A thin gap or a self-touching shell can leave the solver without an answer: a coarser copy closes it."""
    best = None
    for voxel in args.get("voxels", (0.005, 0.0065, 0.008, 0.011)):
        verts, weights = solve(args, voxel)
        empty = int((weights.sum(1) <= 1e-6).sum())
        log(f"bone heat on {len(weights)} points (voxel {voxel}), {empty} without weights")
        if best is None or empty / len(weights) < best[2] / len(best[1]):
            best = verts, weights, empty
        if empty < 0.03 * len(weights):
            break
    verts, weights, empty = best
    if empty > 0.5 * len(weights):
        raise RuntimeError("bone heat found no solution for this body")
    np.savez(args["output"], vertices=verts, weights=weights)
    return {"vertices": len(weights), "unweighted": empty}


def solve(args, voxel):
    empty_scene()
    data = np.load(args["input"])
    ob = new_mesh("body", data["vertices"], data["faces"])
    height = ob.dimensions.z
    close_holes(ob)
    v, f = remesh(ob, voxel * height)
    proxy = new_mesh("proxy", v, f)
    drop_specks(proxy, 0.004)
    names, heads, tails = args["names"], to_blender(data["heads"]), to_blender(data["tails"])
    arm = bpy.data.armatures.new("rig")
    rig = bpy.data.objects.new("rig", arm)
    bpy.context.scene.collection.objects.link(rig)
    select_only(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    for i, name in enumerate(names):
        b = arm.edit_bones.new(name)
        b.head, b.tail = heads[i], tails[i]
        if args["parents"][i] is not None:
            b.parent = arm.edit_bones[args["parents"][i]]
    bpy.ops.object.mode_set(mode="OBJECT")
    select_only(proxy, rig)
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    index = {n: i for i, n in enumerate(names)}
    group = {g.index: index.get(g.name) for g in proxy.vertex_groups}
    weights = np.zeros((len(proxy.data.vertices), len(names)), np.float32)
    for vert in proxy.data.vertices:
        for g in vert.groups:
            if group.get(g.group) is not None:
                weights[vert.index, group[g.group]] = g.weight
    verts, _ = mesh_arrays(proxy, evaluated=False)
    return verts, weights


main(run)
