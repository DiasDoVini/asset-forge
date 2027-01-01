"""Imports the pieces next to this file and builds the scene described in layout.json. Runs inside Unreal Editor:
Tools > Execute Python Script... (the "Python Editor Script Plugin" must be on).

Running it again updates the meshes and replaces only the actors it created. Save the level yourself afterwards.
"""
import json
import os

import unreal

HERE = os.path.dirname(os.path.abspath(__file__))


def import_mesh(path, folder, name):
    ui = unreal.FbxImportUI()
    ui.import_mesh = True
    ui.import_as_skeletal = False
    ui.import_animations = False
    ui.import_materials = True
    ui.import_textures = True
    ui.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    ui.static_mesh_import_data.combine_meshes = True
    ui.static_mesh_import_data.auto_generate_collision = True
    task = unreal.AssetImportTask()
    task.filename = path
    task.destination_path = folder
    task.destination_name = name
    task.automated = True
    task.replace_existing = True
    task.save = True
    task.options = ui
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    mesh = unreal.EditorAssetLibrary.load_asset(folder + "/" + name)
    if not isinstance(mesh, unreal.StaticMesh):
        found = [unreal.load_asset(p) for p in task.imported_object_paths]
        mesh = next((a for a in found if isinstance(a, unreal.StaticMesh)), None)
    if mesh is None:
        raise RuntimeError("Unreal could not import " + os.path.basename(path))
    return mesh


def main():
    with open(os.path.join(HERE, "layout.json"), encoding="utf-8") as f:
        layout = json.load(f)
    tag = "AssetForge:" + layout["name"]
    meshes = {m["name"]: import_mesh(os.path.join(HERE, m["file"]), layout["folder"], m["name"]) for m in layout["meshes"]}
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    with unreal.ScopedEditorTransaction("Asset Forge: " + layout["name"]):
        for a in actors.get_all_level_actors():
            if a.actor_has_tag(tag):
                actors.destroy_actor(a)
        for spec in layout["actors"]:
            a = actors.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(*spec["location_cm"]))
            a.set_actor_rotation(unreal.Quat(*spec["rotation_quat_xyzw"]).rotator(), False)
            a.set_actor_scale3d(unreal.Vector(*spec["scale"]))
            a.static_mesh_component.set_static_mesh(meshes[spec["mesh"]])
            a.set_actor_label(spec["name"])
            a.set_folder_path(layout["name"])
            a.tags = [tag]
    unreal.log("Asset Forge: {} meshes, {} actors".format(len(meshes), len(layout["actors"])))


main()
