"""Runs INSIDE Blender (headless): converts a model, with bones and animations, to GLB or FBX.

Job: src, dst, and optionally
  mesh_only   drop the skeleton and animations (what an auto-rigger wants)
  apply_pose  with mesh_only: keep the shape of the current pose
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def read_job():
    return json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))


def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = 30


def load(src):
    ext = Path(src).suffix.lower()
    if ext == ".blend":
        with bpy.data.libraries.load(src, link=False) as (there, here):
            here.scenes = there.scenes[:1]
        scene = here.scenes[0]
        bpy.context.window.scene = scene
        return
    if ext == ".fbx":
        # the older importer reads bones the way the glTF exporter expects; the new one is the fallback
        try:
            bpy.ops.preferences.addon_enable(module="io_scene_fbx")
            bpy.ops.import_scene.fbx(filepath=src, automatic_bone_orientation=False, ignore_leaf_bones=False)
        except (AttributeError, RuntimeError):
            if not hasattr(bpy.ops.wm, "fbx_import"):
                raise
            clear()
            bpy.ops.wm.fbx_import(filepath=src)
    elif ext == ".bvh":
        bpy.ops.preferences.addon_enable(module="io_anim_bvh")
        bpy.ops.import_anim.bvh(filepath=src, global_scale=1.0, update_scene_fps=True, update_scene_duration=True)
        # BVH has no unit; a person is 1 to 3 m tall
        for o in armatures():
            size = max(o.dimensions)
            if size > 10:
                o.scale = [0.01] * 3 if size < 1000 else [0.001] * 3
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=src, bone_heuristic="TEMPERANCE", disable_bone_shape=True)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=src)
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=src)
    elif ext == ".ply":
        bpy.ops.wm.ply_import(filepath=src)
    elif ext == ".abc":
        bpy.ops.wm.alembic_import(filepath=src)
    elif ext.startswith(".usd"):
        bpy.ops.wm.usd_import(filepath=src)
    elif ext == ".dae":
        if not hasattr(bpy.ops.wm, "collada_import"):
            raise RuntimeError("this Blender version no longer reads Collada (.dae): export FBX instead")
        bpy.ops.wm.collada_import(filepath=src)
    else:
        raise RuntimeError("unsupported file: " + ext)


def armatures():
    return [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]


def meshes():
    return [o for o in bpy.context.scene.objects if o.type == "MESH"]


def skinned():
    return [o for o in meshes() if any(m.type == "ARMATURE" and m.object for m in o.modifiers)]


def loosen():
    """A bone connected to its parent cannot move, and importers connect any bone that starts where the parent ends:
    without this the hips stop going up and down."""
    for a in armatures():
        bpy.context.view_layer.objects.active = a
        a.hide_set(False)
        bpy.ops.object.mode_set(mode="EDIT")
        for b in a.data.edit_bones:
            b.use_connect = False
        bpy.ops.object.mode_set(mode="OBJECT")


def curves(action):
    if hasattr(action, "layers") and len(action.layers):                # Blender 4.4 and newer
        return [c for layer in action.layers for strip in layer.strips for bag in getattr(strip, "channelbags", []) for c in bag.fcurves]
    return list(getattr(action, "fcurves", []))


def start_at_zero():
    """FBX animations land on frame 1: without this every trip through Blender delays them by a frame."""
    for action in bpy.data.actions:
        start = action.frame_range[0]
        for c in curves(action):
            for k in c.keyframe_points:
                x = k.co.x - start
                if abs(x - round(x)) < 0.02:           # 31.9999: the exporter would drop the last frame
                    x = round(x)
                move = x - k.co.x
                k.co.x = x
                k.handle_left.x += move
                k.handle_right.x += move
            c.update()
    scene = bpy.context.scene
    scene.frame_start = 0
    scene.frame_end = max([int(a.frame_range[1] + 0.999) for a in bpy.data.actions] or [1])


def used_alpha(mat, image):
    """Lowest alpha of the texture where the meshes use it: the empty area between UV islands is often transparent."""
    w, h = image.size
    pixels = np.empty(w * h * image.channels, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    alpha = pixels.reshape(h, w, image.channels)[..., 3]
    found = []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or not ob.data.uv_layers.active:
            continue
        slots = [i for i, s in enumerate(ob.material_slots) if s.material == mat]
        me = ob.data
        if not slots or not me.polygons:
            continue
        uv = np.empty(len(me.loops) * 2, dtype=np.float32)
        me.uv_layers.active.data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2)
        me.calc_loop_triangles()
        tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("loops", tri)
        which = np.empty(len(me.loop_triangles), dtype=np.int32)
        me.loop_triangles.foreach_get("material_index", which)
        corners = uv[tri.reshape(-1, 3)[np.isin(which, slots)]]
        for weights in ((1 / 3, 1 / 3, 1 / 3), (0.6, 0.2, 0.2), (0.2, 0.6, 0.2), (0.2, 0.2, 0.6)):
            at = np.einsum("tcu,c->tu", corners, np.array(weights, dtype=np.float32)) % 1.0
            found.append(alpha[(at[:, 1] * h).astype(int) % h, (at[:, 0] * w).astype(int) % w])
    return np.concatenate(found) if found else alpha.ravel()


def solid_materials():
    """FBX import links the alpha of every texture that has the channel, even when nothing visible is transparent."""
    for mat in bpy.data.materials:
        for node in (mat.node_tree.nodes if mat.node_tree else []):
            socket = node.inputs.get("Alpha") if node.type == "BSDF_PRINCIPLED" else None
            image = getattr(socket.links[0].from_node, "image", None) if socket and socket.is_linked else None
            if image is None or not image.size[0]:
                continue
            if image.channels < 4 or np.mean(used_alpha(mat, image) < 0.95) < 0.005:
                mat.node_tree.links.remove(socket.links[0])
                socket.default_value = 1.0


def stand_in(arm):
    """A skeleton without a mesh is exported without a skin: a tiny triangle tied to every bone keeps the bind pose."""
    m = bpy.data.meshes.new("forge_skeleton")
    m.from_pydata([(0, 0, 0), (0.001, 0, 0), (0, 0.001, 0)], [], [(0, 1, 2)])
    o = bpy.data.objects.new("forge_skeleton", m)
    bpy.context.scene.collection.objects.link(o)
    o.parent = arm
    for b in arm.data.bones:
        o.vertex_groups.new(name=b.name).add([0, 1, 2], 1.0, "REPLACE")
    o.modifiers.new("Armature", "ARMATURE").object = arm


def drop_skeletons(apply_pose):
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes():
        bpy.context.view_layer.objects.active = o
        o.select_set(True)
        for m in list(o.modifiers):
            if m.type == "ARMATURE":
                if apply_pose:
                    bpy.ops.object.modifier_apply(modifier=m.name)
                else:
                    o.modifiers.remove(m)
        world = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = world
        o.vertex_groups.clear()
    for o in [o for o in bpy.context.scene.objects if o.type != "MESH"]:
        bpy.data.objects.remove(o, do_unlink=True)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)


def report():
    return {"meshes": len(meshes()), "skinned": len(skinned()), "bones": [b.name for a in armatures() for b in a.data.bones],
            "actions": [a.name for a in bpy.data.actions], "blender": bpy.app.version_string,
            "triangles": sum(len(p.vertices) - 2 for o in meshes() for p in o.data.polygons)}


def save(dst):
    ext = Path(dst).suffix.lower()
    if ext == ".glb":
        bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", export_animations=True, export_animation_mode="ACTIONS",
                                  export_skins=True, export_def_bones=False, export_yup=True, export_apply=False,
                                  export_force_sampling=True, export_optimize_animation_size=False)
    elif ext == ".fbx":
        bpy.ops.preferences.addon_enable(module="io_scene_fbx")
        bpy.ops.export_scene.fbx(filepath=dst, path_mode="COPY", embed_textures=True, add_leaf_bones=False, bake_anim=bool(bpy.data.actions),
                                 bake_anim_use_all_actions=True, bake_anim_use_nla_strips=False, mesh_smooth_type="FACE",
                                 apply_scale_options="FBX_SCALE_UNITS", object_types={"ARMATURE", "MESH", "EMPTY"})
    else:
        raise RuntimeError("unsupported destination: " + ext)


def main():
    job = read_job()
    clear()
    load(job["src"])
    loosen()
    start_at_zero()
    solid_materials()
    info = report()
    if job.get("mesh_only"):
        drop_skeletons(job.get("apply_pose", False))
    elif Path(job["dst"]).suffix.lower() == ".glb" and not skinned():
        arms = armatures()
        if arms and not meshes():
            stand_in(max(arms, key=lambda a: len(a.data.bones)))
    save(job["dst"])
    Path(job["result"]).write_text(json.dumps(info), encoding="utf-8")


main()
