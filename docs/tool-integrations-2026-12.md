# Connecting Asset Forge to other tools (December 2026)

What each tool offers to a program or an AI agent, what it costs, and what we do with it. Facts were read from the linked
pages in December 2026. "Unconfirmed" marks what we only found in secondary sources; "seen here" marks what we checked on
an installed copy.

Verdicts: **integrate** (the forge drives it), **import only** (a person uses the tool, the forge sends and receives
files), **skip**.

## Summary

| Tool | Licence / price | Agent-drivable | Verdict |
|---|---|---|---|
| Unreal Engine 5.9 | Epic EULA, free below the revenue threshold | Yes: commandlet, Python, remote execution, own MCP | **Integrate** (first priority) |
| Blender 4.5+ | GPL, free | Yes: headless Python, official and community MCP | **Integrate** |
| Godot 4 | MIT, free | Yes: headless CLI, community MCP | **Integrate** through files and the CLI |
| Unity 6 | Proprietary, free tier | Yes: batch mode, official MCP in the AI package | Import only for now |
| Mixamo | Free with an Adobe account | No (terms forbid automation) | Import only, by hand |
| AccuRIG 2 | Free Windows app | No API or command line found | Import only |
| Cascadeur | Free plan is non-commercial | Own MCP and Python inside the app | Import only (paid plan); skip on Free |
| Krita, Aseprite, Material Maker | GPL / paid source-available / MIT | Command line | Integrate later, small |
| SkinTokens, UniRig | MIT | Local model | Evaluate as automatic riggers |
| Kimodo | Apache code, NVIDIA open weights | Local model | Evaluate for text to motion |

## Unreal Engine

- **Headless import (what we use).** `UnrealEditor-Cmd <project> -run=pythonscript -script=...` runs a Python script in the
  editor without a window. Documented in [Scripting the editor with Python](https://dev.epicgames.com/documentation/unreal-engine/scripting-the-unreal-editor-using-python)
  and the [command-line reference](https://dev.epicgames.com/documentation/unreal-engine/unreal-engine-command-line-arguments-reference).
  Compiling materials needs a renderer: `-nullrhi` fails, `-AllowCommandletRendering -RenderOffscreen` works (seen here, 5.9).
- **Open editor (what we use, opt-in).** The Python plugin has remote execution (*Project Settings > Python > Enable Remote
  Execution*), off by default. It accepts any Python sent to it, without a password, so the forge only uses it bound to
  this computer (127.0.0.1) and only in projects the user allowed.
- **Epic's own MCP server.** 5.9 ships the experimental [Unreal MCP](https://dev.epicgames.com/documentation/unreal-engine/unreal-mcp-in-unreal-editor)
  plugin with toolsets for Blueprints, materials, Niagara and more. The server does not start by itself, listens on
  `127.0.0.1:8000/mcp`, has no authentication and Epic advises against exposing it. Good for a person working with an agent
  inside the editor; we document it and do not depend on it. The bridge does call one of its toolsets, the text form of
  Blueprints, to write the graphs of playable characters.
- **Import format.** [Interchange](https://dev.epicgames.com/documentation/unreal-engine/importing-assets-using-interchange-in-unreal-engine)
  imports glTF for static and skeletal meshes with animations (seen here). FBX through Interchange is still experimental, so
  the forge sends GLB and does not need FBX or Blender for Unreal.
- **Remote Control API** ([docs](https://dev.epicgames.com/documentation/unreal-engine/remote-control-for-unreal-engine)): HTTP
  access to objects, beta. Skip: more setup and exposure than Python for the same result.
- Community MCPs, all MIT: [ChiR24/Unreal_mcp](https://github.com/ChiR24/Unreal_mcp),
  [chongdashu/unreal-mcp](https://github.com/chongdashu/unreal-mcp), [runreal/unreal-mcp](https://github.com/runreal/unreal-mcp)
  (uses the same remote execution as we do). Not needed.

## Blender

- **Headless.** `blender --background --disable-autoexec --python script.py` is the base of the round trip. We start one
  process per task and never leave a port open. `--disable-autoexec` keeps scripts stored in a .blend from running.
- **Official MCP** from the [Blender Lab](https://www.blender.org/lab/mcp-server/)
  ([code](https://projects.blender.org/lab/blender_mcp)): GPL, Blender 5.1 or newer (version and tool list unconfirmed). It
  runs the code it receives without guards ([comparison](https://www.strayspark.studio/blog/official-blender-mcp-server-comparison-2026)).
  Optional: the user installs it if they want to talk to an open Blender.
- **Community MCP** [ahujasid/blender-mcp](https://github.com/ahujasid/blender-mcp): very popular, GPL from 2.4.0. Its socket
  (9876) has no authentication and telemetry is on by default: set `DISABLE_TELEMETRY=true` and
  `BLENDER_MCP_SAFE_MODE=1`. Optional, same terms.

## Unity and Godot

- **Unity** has an official MCP inside the `com.unity.ai.assistant` package
  ([changelog](https://docs.unity3d.com/Packages/com.unity.ai.assistant@2.11/changelog/CHANGELOG.html)); Unity's own pages disagree on whether
  it needs a subscription ([one](https://unity.com/features/ai), [other](https://unity.com/blog/unity-ai-mcp-how-to-get-started)). The MIT
  [CoplayDev/unity-mcp](https://github.com/CoplayDev/unity-mcp) is the solid community option. For now the forge writes files Unity imports by
  itself.
- **Godot** imports from the command line: `godot --headless --import`
  ([docs](https://docs.godotengine.org/en/stable/tutorials/editor/command_line_tutorial.html)). Community MCPs, MIT:
  [hi-godot/godot-ai](https://github.com/hi-godot/godot-ai), [Coding-Solo/godot-mcp](https://github.com/Coding-Solo/godot-mcp).

## Rigging and animation

- **Mixamo.** Free and royalty-free inside games; the raw files may not be redistributed nor used to train models
  ([FAQ](https://helpx.adobe.com/au/creative-cloud/faq/mixamo-faq.html),
  [community answer](https://community.adobe.com/questions-696/mixamo-faq-licensing-royalties-ownership-eula-and-tos-589400)). Adobe's
  [general terms](https://www.adobe.com/legal/terms.html) bar scraping and automated access. So the forge exports a file, opens the site,
  and the person uploads and downloads. Files returned may have the `mixamorig:` prefix or not, and have no root bone.
- **AccuRIG 2.** Free Windows app; exporting needs a free account (unconfirmed). Exports FBX with a target preset, or USD
  ([manual](https://manual.reallusion.com/AccuRig-2/2.0/09-add-motions/export.htm)). No command line, API or MCP found.
- **Cascadeur.** Has an [MCP server](https://cascadeur.com/help/category/327) and Python inside the app on every plan. The free plan only
  exports its own format and is non-commercial, preparatory work included ([plans](https://cascadeur.com/plans),
  [agreement](https://cascadeur.com/agreement)); the Indie plan adds FBX, DAE, USD and glTF. The forge accepts what a paid plan exports.
- **Automatic riggers to test:** [SkinTokens](https://github.com/VAST-AI-Research/SkinTokens) (MIT code and
  [weights](https://huggingface.co/VAST-AI/SkinTokens), 14 GB of VRAM) and [UniRig](https://github.com/VAST-AI-Research/UniRig) (MIT, 8 GB;
  licence of the weights to confirm). Make-It-Animatable was trained on Mixamo data and RigAnything is non-commercial: skip.
- **Text to motion to test:** [Kimodo](https://github.com/nv-tlabs/kimodo), Apache code with weights under NVIDIA's open model licence, BVH
  output. Use the SOMA variant, not SMPL-X. **Video to motion:** [GEM-X](https://github.com/NVlabs/GEM-X). Tools built on SMPL (GVHMR and
  others) do not allow games.
- **Rokoko** has a free plan with 30 seconds a month ([pricing](https://rokoko.com/pricing/)); import only.

### Motion libraries

| Library | Licence | Use |
|---|---|---|
| [Quaternius Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html) | CC0 | Yes, may be bundled |
| [100STYLE](https://www.ianxmason.com/100style/) | CC BY 4.0 | Yes, with credit |
| [CMU Mocap](https://mocap.cs.cmu.edu/) | Free use (read the site's text before bundling) | Probably |
| Bandai Namco, LAFAN1, AMASS | Non-commercial | No |
| [Epic Game Animation Sample](https://www.fab.com/listings/98ff449d-79db-4f54-9303-75486c4fb9d9) | Unreal only, no use with AI | Keep away from the forge |

## Art tools

- **Krita**: `krita in.kra --export --export-filename out.png` ([docs](https://docs.krita.org/en/reference_manual/linux_command_line.html)).
- **Aseprite**: `aseprite -b` runs Lua scripts and exports sheets; the [EULA](https://raw.githubusercontent.com/aseprite/aseprite/main/EULA.txt)
  forbids redistributing builds, so only for people who own it. The forge already reads and writes `.aseprite` by itself.
- **Material Maker**: MIT, exports for Unreal from the [command line](https://rodzill4.github.io/material-maker/doc/command_line.html). ArmorPaint
  has no command line: skip.

## Rules the bridge follows

1. One process per task instead of a server that stays open. Anything that listens is opt-in and bound to this computer.
2. The user names the destination on every send. The forge writes only under `/Game/AssetForge` and never over an asset it did not create.
3. Websites are opened for the person, never driven by us.
4. The origin of an imported file (tool and licence reminder) is kept with the asset.
