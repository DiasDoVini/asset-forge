# Connected tools

How to take assets from the forge to Unreal Engine, Blender and the rigging tools, and how to bring work back. What was evaluated and why
is in [tool-integrations-2026-12.md](tool-integrations-2026-12.md).

Everything starts from **Send to** on an asset's page. The tools found on the computer are in **Options › Connected tools**.

## Unreal Engine 5

1. In **Options › Connected tools**, add the project's `.uproject`. This only allows it to receive assets.
2. Close the project in Unreal. On the asset, **Send to › Unreal Engine**, choose the project and send. There is no default project.

Unreal runs without a window, imports and closes. The first time in a project takes longer because of shaders. Sending again updates the same
assets, so levels and Blueprints that use them stay connected.

| Asset | Becomes |
|---|---|
| Mesh | Static Mesh in centimetres, convex collision, Nanite or 3 LODs, material instances with colour, normal and ORM |
| Character with skeleton | Skeletal Mesh, Skeleton, Physics Asset, one Animation Sequence per clip, IK Rig, and a retargeter if the project has the UE5 mannequin |
| Material set | Material instance of `M_AF_Surface` |
| Image, sprite animation | Texture and Paper2D sprite or flipbook |
| Sound | Sound Wave (loop on for music and ambience) |
| Shader or particle effect | Animated flipbook material |

**Playable character.** With `character=third_person`, `vr` or `both`, a rigged character also gets:

- `BP_<Name>`: camera behind, keyboard and gamepad, walk, run (Shift), jump. Speeds are measured from the animations so the feet do not slide.
- `BP_<Name>_VR`: the body follows the headset, hands follow the controllers (arm IK), stick to walk and turn. Add `IMC_AF_VR` in *Project
  Settings › Enhanced Input › Default Mapping Contexts*, or OpenXR does not deliver the controllers. Projects with forward rendering get LODs
  instead of Nanite by default.

Needs clips named like idle, walk and run (the animation library sets have them). The graphs are written with a Blueprint text toolset that
comes with Unreal 5.9 and is still experimental; on versions without it the character is imported without the Blueprint.

**What it never does**

- It writes only under `Content/AssetForge`, and an asset there that the forge did not create is refused, not overwritten.
  `asset-forge.json` in that folder lists what the forge created.
- It does not edit the `.uproject` or the project's settings.
- It does not use another engine version than the project's, because that would convert the project.
- Values you change in our material instances survive a new send, unless the same value changed in the forge. Other edits made in Unreal to an
  asset the forge created are replaced: duplicate the asset outside `AssetForge` to change it.

**Sending into the open editor** is off by default. To use it, turn it on for that project in Connected tools and, in Unreal, *Project Settings ›
Plugins › Python › Enable Remote Execution*. That lets programs on your computer run Python in the editor while it is open, so leave it off if you do
not need it.

```powershell
uv run forge unreal status
uv run forge unreal add D:\Games\MyGame\MyGame.uproject
uv run forge unreal send barrel hero -p my-game --to MyGame -O character=third_person
```

## Blender

Blender is free and stays a separate program. The forge finds an installed 4.2 or newer.

- **Send to › Blender** opens the version. In Blender press **N**, open the **Asset Forge** tab and use **Send back**; then **Bring back as a new
  version** here. Nothing is installed in Blender. A character comes back with its skeleton and animations.
- It also reads and writes FBX for the forge, without a window and with the scripts inside `.blend` files disabled.
- To let an agent work in an open Blender, use one of the MCP servers in the research document; the user installs it. It is not needed for
  anything above.

`forge blender status | open <ref> | back <slug>`

## Mixamo, AccuRIG and Cascadeur

These are used by hand; the forge does not automate the sites. **Send to › Mixamo** (or the other two) writes the FBX the tool accepts, opens the
folder and the tool, and shows the steps. When the file comes back to the return folder, or to a folder you chose to watch, it appears in the
same window: **Attach**.

- An animation is moved onto the character's own skeleton. A rig replaces the character's skeleton and keeps its mesh, textures and animations. A model
  that had no skeleton becomes a new asset, `<name>-rig`.
- Bone names of Mixamo, AccuRIG / Character Creator, Cascadeur, Unreal and the usual Blender spellings are recognised and turned into Unreal's.
- **In place** removes the travel of walks and runs, so that the game moves the character.
- The same files can be imported directly: choose the character as the destination, or use `forge asset import walk.fbx --asset hero -p my-game`.

Licences to remember: Mixamo files may be used in games but not redistributed on their own; Cascadeur's free plan does not export FBX and is
non-commercial, so this route needs a paid plan.

`forge handoff start hero mixamo -p my-game`, `forge handoff list`, `forge handoff attach <file>`

## Agents

MCP: `engine_status`, `send_to_engine`, `open_in_blender`, `rig_hand_off`. Project chat: `engine_status`, `send_to_engine`, `open_in_blender`.
The agent must ask which Unreal project to use.

## Code

`forge_core/bridge/`: `unreal_find` (installs and projects), `unreal_stage` (files for each kind of asset), `unreal` (runs Unreal),
`engine_scripts/` (runs inside Unreal), `blender` + `blender_scripts/`, `inbox` (rigging tools). `forge_3d/rig_import.py` and
`geometry/bone_names.py` read the files that come back.
