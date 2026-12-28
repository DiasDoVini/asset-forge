"""Runs INSIDE Blender (with a window): opens an asset of the forge and adds the "Asset Forge" side panel.

Nothing is installed: the panel exists only in this session. "Send back" writes a GLB to the return folder; the forge
picks it up from there and saves it as a new version.
"""
import json
import sys
import time
from pathlib import Path

import bpy

JOB = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))


def load():
    if Path(JOB["blend"]).exists():             # the same version was opened before: continue from there
        bpy.ops.wm.open_mainfile(filepath=JOB["blend"], use_scripts=False)
        return
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.context.scene.render.fps = 30
    ext = Path(JOB["src"]).suffix.lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=JOB["src"], disable_bone_shape=True)
    elif ext == ".fbx":
        bpy.ops.preferences.addon_enable(module="io_scene_fbx")
        bpy.ops.import_scene.fbx(filepath=JOB["src"])
    elif ext in (".obj", ".stl", ".ply"):
        getattr(bpy.ops.wm, ext[1:] + "_import")(filepath=JOB["src"])
    bpy.ops.wm.save_as_mainfile(filepath=JOB["blend"])


class FORGE_OT_send_back(bpy.types.Operator):
    bl_idname = "forge.send_back"
    bl_label = "Send back to Asset Forge"
    bl_description = "Exports the scene; the forge saves it as a new version of the asset"

    selected: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        out = Path(JOB["out"])
        tmp = out / "writing.tmp.glb"
        bpy.ops.export_scene.gltf(filepath=str(tmp), export_format="GLB", use_selection=self.selected, export_apply=not bpy.data.armatures,
                                  export_animation_mode="ACTIONS")
        tmp.replace(out / time.strftime("%Y%m%d-%H%M%S.glb"))
        bpy.ops.wm.save_mainfile()
        self.report({"INFO"}, "Sent: in Asset Forge choose Bring back")
        return {"FINISHED"}


class FORGE_PT_panel(bpy.types.Panel):
    bl_label = "Asset Forge"
    bl_idname = "FORGE_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Asset Forge"

    def draw(self, context):
        c = self.layout.column()
        c.label(text=JOB["name"])
        c.label(text=JOB["ref"])
        c.operator("forge.send_back", icon="EXPORT")
        c.operator("forge.send_back", text="Send only the selection").selected = True


def show_sidebar():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == "VIEW_3D":
                a.spaces.active.show_region_ui = True
                a.spaces.active.shading.type = "MATERIAL"
    return None


load()
for cls in (FORGE_OT_send_back, FORGE_PT_panel):
    bpy.utils.register_class(cls)
if not bpy.app.background:
    bpy.app.timers.register(show_sidebar, first_interval=0.5)
elif JOB.get("result"):                           # only used by the automatic check of this script
    bpy.ops.forge.send_back()
    Path(JOB["result"]).write_text(json.dumps({"objects": len(bpy.data.objects)}), encoding="utf-8")
