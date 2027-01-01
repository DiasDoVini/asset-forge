"""Runs INSIDE Blender (headless): converts a model, with bones and animations, to GLB or FBX.

Job: src, dst, and optionally
  mesh_only   drop the skeleton and animations (what an auto-rigger wants)
  apply_pose  with mesh_only: keep the shape of the current pose
  texture_size  reduce larger images to this
  textures      "alongside": PNG files next to dst instead of inside the FBX
  static        one mesh for Unreal: name, front, pivot, sockets
  kit           dst is a layout.json: one FBX per different mesh and the place of every copy (name, folder)

Points in the job are in the space of the glTF file (meters, Y up). Blender shows them as (x, -z, y), and both of Unreal's
importers turn Blender's (x, y, z) into (x, -y, z) in centimeters.
"""
import hashlib
import json
import math
import re
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector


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


# ---------------------------------------------------------------- textures

def shrink_textures(size):
    for im in bpy.data.images:
        w, h = im.size
        if size and max(w, h) > size:
            k = size / max(w, h)
            im.scale(max(1, round(w * k)), max(1, round(h * k)))


def textures_alongside(folder):
    """PNG files named by what they show: the same picture used by several models is one file."""
    names = []
    for im in bpy.data.images:
        if not im.size[0] or not im.users:
            continue
        px = np.empty(im.size[0] * im.size[1] * im.channels, dtype=np.float32)
        im.pixels.foreach_get(px)
        name = "T_" + hashlib.sha256((px * 255 + 0.5).astype(np.uint8).tobytes() + str(tuple(im.size)).encode()).hexdigest()[:12] + ".png"
        path = Path(folder) / name
        im.file_format = "PNG"
        im.filepath_raw = str(path)
        im.save()
        if im.packed_file:
            im.unpack(method="REMOVE")
            im.filepath = str(path)
        im.name = name[:-4]
        names.append(name)
    return sorted(set(names))


def name_materials():
    """Every generated model calls its material the same: importing a second one into the same folder would repaint the first.
    Named by what they show, two parts of one model still share theirs."""
    for mat in bpy.data.materials:
        node = next((n for n in (mat.node_tree.nodes if mat.node_tree else []) if n.type == "BSDF_PRINCIPLED"), None)
        if node is None:
            continue
        socket = node.inputs["Base Color"]
        image = None
        queue = [link.from_node for link in socket.links]
        while queue and image is None:                 # a vertex color or a tint may sit between the texture and the shader
            at = queue.pop(0)
            image = getattr(at, "image", None)
            queue += [link.from_node for i in at.inputs for link in i.links]
        look = [round(float(v), 3) for n in ("Base Color", "Metallic", "Roughness") for v in np.ravel(node.inputs[n].default_value)]
        known = image.name if image is not None and image.name.startswith("T_") else None
        code = known[2:] if known else hashlib.sha256(repr((mat.name, image and image.name, look)).encode()).hexdigest()[:12]
        mat.name = "M_" + code


# ---------------------------------------------------------------- Unreal

TO_X = {"keep": 0, "+x": 0, "+z": 90, "-z": -90, "-x": 180}


def from_gltf(p):
    return Vector((p[0], -p[2], p[1]))


def centimeters():
    """The FBX then says what it holds: centimeters, without a scale on the nodes."""
    bpy.context.scene.unit_settings.scale_length = 0.01


def one_mesh(name):
    obs = meshes()
    if not obs:
        raise RuntimeError("the file has no mesh")
    for o in obs:
        if o.data.users > 1:
            o.data = o.data.copy()
        o.data.transform(o.matrix_world)
        if o.matrix_world.determinant() < 0:
            o.data.flip_normals()
        o.parent = None
        o.matrix_world = Matrix.Identity(4)
    bpy.ops.object.select_all(action="DESELECT")
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[0]
    if len(obs) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    ob.name = ob.data.name = name
    return ob


def static_mesh(spec):
    ob = one_mesh(spec["name"])
    co = np.empty(len(ob.data.vertices) * 3, dtype=np.float32)
    ob.data.vertices.foreach_get("co", co)
    lo, hi = co.reshape(-1, 3).min(0), co.reshape(-1, 3).max(0)
    pivot = Vector((0, 0, 0))
    if isinstance(spec["pivot"], list):
        pivot = from_gltf(spec["pivot"])
    elif spec["pivot"] != "keep":
        pivot = Vector(((lo + hi) / 2).tolist())
        if spec["pivot"] == "bottom_center":
            pivot.z = float(lo[2])
    turn = Matrix.Rotation(math.radians(TO_X[spec["front"]]), 4, "Z")
    place = Matrix.Scale(100, 4) @ turn @ Matrix.Translation(-pivot)
    ob.data.transform(place)
    basis = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))          # glTF axes -> Blender axes
    for s in spec["sockets"]:
        e = bpy.data.objects.new("SOCKET_" + s["name"], None)
        bpy.context.scene.collection.objects.link(e)
        e.parent = ob
        r = basis @ Euler([math.radians(a) for a in s["rotation"]]).to_matrix() @ basis.transposed()
        # the exporter turns the mesh node to Y up and Unreal undoes it in the vertices only: the socket carries the opposite turn
        undo = Matrix.Rotation(math.radians(90), 4, "X")
        e.matrix_local = Matrix.Translation(place @ from_gltf(s["position"])) @ (turn.to_3x3() @ r @ turn.to_3x3().transposed()).to_4x4() @ undo
    centimeters()


def shape_of(o):
    """The same for copies of one piece, also when the file repeats the mesh instead of sharing it."""
    me = o.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    corners = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", corners)
    uv = np.empty(len(me.loops) * 2 if me.uv_layers.active else 0, dtype=np.float32)
    if len(uv):
        me.uv_layers.active.data.foreach_get("uv", uv)
    mats = [m.name for m in me.materials if m]
    return hashlib.sha256(co.tobytes() + corners.tobytes() + uv.tobytes() + repr(mats).encode()).hexdigest()


def kit(dst, spec):
    """One FBX per different mesh and a layout with the Unreal transform of every copy."""
    folder = Path(dst).parent
    groups = {}
    for o in meshes():
        groups.setdefault(shape_of(o), []).append(o)
    pieces, actors, used = [], [], set()
    for obs in groups.values():
        base = "SM_" + "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", re.sub(r"\.\d+$", "", obs[0].name)) if w)
        name, n = base, 2
        while name.lower() in used:
            name, n = "{}{}".format(base, n), n + 1
        used.add(name.lower())
        pieces.append((name, obs[0].data))
        for o in obs:
            at, q, scale = o.matrix_world.decompose()
            actors.append({"mesh": name, "name": o.name, "location_cm": [round(v * 100, 3) for v in (at.x, -at.y, at.z)],
                           "rotation_quat_xyzw": [round(v, 6) for v in (-q.x, q.y, -q.z, q.w)], "scale": [round(v, 5) for v in scale]})
    for o in list(bpy.context.scene.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    centimeters()
    files = []
    for name, data in pieces:
        data.transform(Matrix.Scale(100, 4))
        ob = bpy.data.objects.new(name, data)
        bpy.context.scene.collection.objects.link(ob)
        bpy.context.view_layer.update()
        save(str(folder / (name + ".fbx")), embed=False)
        files.append(name + ".fbx")
        bpy.data.objects.remove(ob, do_unlink=True)
    Path(dst).write_text(json.dumps({
        "name": spec["name"], "folder": spec["folder"], "units": "centimeters",
        "axes": "Unreal: X = model X, Y = model front (glTF Z), Z = up",
        "meshes": [{"name": n, "file": f} for (n, _), f in zip(pieces, files)], "actors": actors}, indent=1), encoding="utf-8")
    return files


def save(dst, embed=True):
    ext = Path(dst).suffix.lower()
    if ext == ".glb":
        bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", export_animations=True, export_animation_mode="ACTIONS",
                                  export_skins=True, export_def_bones=False, export_yup=True, export_apply=False,
                                  export_force_sampling=True, export_optimize_animation_size=False)
    elif ext == ".fbx":
        bpy.ops.preferences.addon_enable(module="io_scene_fbx")
        bpy.ops.export_scene.fbx(filepath=dst, path_mode="COPY" if embed else "STRIP", embed_textures=embed, add_leaf_bones=False, bake_anim=bool(bpy.data.actions),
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
    shrink_textures(job.get("texture_size"))
    embed = job.get("textures", "embed") == "embed"
    if not embed:
        info["textures"] = textures_alongside(Path(job["dst"]).parent)
    if job.get("kit") or job.get("static") or not embed:
        name_materials()
    if job.get("kit"):
        info["files"] = kit(job["dst"], job["kit"])
    else:
        if job.get("static"):
            static_mesh(job["static"])
        save(job["dst"], embed)
    Path(job["result"]).write_text(json.dumps(info), encoding="utf-8")


main()
