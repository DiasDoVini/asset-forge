<div align="center">

<img src="branding/icon.png" width="112" height="112" alt="">

# Asset Forge

**A local generator of game assets: 2D, 3D, audio, VFX, video and maps.**

**English** · [Português (Brasil)](README.pt-BR.md)

[![CI](https://github.com/DiasDoVini/asset-forge/actions/workflows/ci.yml/badge.svg)](https://github.com/DiasDoVini/asset-forge/actions/workflows/ci.yml)

<img src="docs/images/en/gallery.webp" alt="Gallery of a project with swords, a shield, knights, a portal and a lantern">

</div>

A **local** game asset generator built on [ComfyUI](https://github.com/comfyanonymous/ComfyUI). It covers **2D** (including
pixel art and sprite animation), **3D**, **audio**, **VFX** and **video**, with three interfaces over the same core: a
**web UI**, a **CLI** and an **MCP server** for AI agents such as Claude Code.

> **Status: functional alpha.** Developed and tested on Windows 11 with a 16 GB NVIDIA GPU. Expect rough edges elsewhere.

## Highlights

| &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; | Area | What it does |
|---|---|---|
| <img src="docs/images/icons/layers.svg" width="40" height="40" alt=""> | **Projects with a style** | A global style that every generation inherits, versioned assets with lineage, folders and categories |
| <img src="docs/images/icons/image.svg" width="40" height="40" alt=""> | **2D** | Text/image → 2D, editing, upscaling, background removal, sprite sheets, tiles, seamless textures, normal maps, atlases |
| <img src="docs/images/icons/grid-2x2.svg" width="40" height="40" alt=""> | **Sprites and pixel art** | A sprite editor with layers, frames, palettes, tilemaps and effects that opens `.aseprite`, `.pxo`, PSD and KRA; and Pixel Studio: deterministic pixel art (no AI) with a locked canvas, pivot and palette, plus acceptance validators |
| <img src="docs/images/icons/box.svg" width="40" height="40" alt=""> | **3D** | Text/image → 3D (Hunyuan3D 2.1, TRELLIS.2), modeling by script (Sculta), mesh editing, UVs, PBR textures and rigging |
| <img src="docs/images/icons/person-standing.svg" width="40" height="40" alt=""> | **Characters** | Head, body and props made separately, approved stage by stage, then assembled with a skeleton, animations and levels of detail |
| <img src="docs/images/icons/map.svg" width="40" height="40" alt=""> | **Maps** | A map generator and editor (terrain, paths, regions, rule-based scatter, any outline) that exports to Unreal, Unity, Godot and Tiled. See [docs/maps.md](docs/maps.md) |
| <img src="docs/images/icons/volume-2.svg" width="40" height="40" alt=""> | **Audio** | Sound effects, music, retro sounds (sfxr), editing and mixing |
| <img src="docs/images/icons/flame.svg" width="40" height="40" alt=""> | **VFX** | Portable GLSL shaders and particle systems, exported to Godot, Unity and XNA/tModLoader |
| <img src="docs/images/icons/clapperboard.svg" width="40" height="40" alt=""> | **Video** | Text/image → video (Wan 2.2), extending, regenerating sections and editing |
| <img src="docs/images/icons/library.svg" width="40" height="40" alt=""> | **Asset library** | Free models, materials and skies from Poly Haven, ambientCG and KayKit, with source and license recorded |
| <img src="docs/images/icons/send.svg" width="40" height="40" alt=""> | **Connected tools** | One click to import into an Unreal Engine 5 project, edit in Blender and bring back, or rig in Mixamo and AccuRIG. See [docs/connected-tools.md](docs/connected-tools.md) |
| <img src="docs/images/icons/wand-sparkles.svg" width="40" height="40" alt=""> | **Guided generation** | Claude reviews the previews and asks for adjustments until the result meets the brief |
| <img src="docs/images/icons/sparkles.svg" width="40" height="40" alt=""> | **Creator Souls** | Reusable style and references drawn from a collection |
| <img src="docs/images/icons/bot.svg" width="40" height="40" alt=""> | **Agents (MCP)** | Claude Code and other agents can create projects, run any pipeline and export assets |
| <img src="docs/images/icons/activity.svg" width="40" height="40" alt=""> | **Job queue** | History, retries and an assistant that diagnoses failed jobs |

## Screenshots

<table>
<tr>
<td width="50%" valign="top"><a href="docs/images/en/create.webp"><img src="docs/images/en/create.webp" alt="Create page"></a><br><b>Create</b><br>Start from what you want to make</td>
<td width="50%" valign="top"><a href="docs/images/en/character.webp"><img src="docs/images/en/character.webp" alt="3D knight with animations"></a><br><b>Characters</b><br>Rigged, animated and ready for the game</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="docs/images/en/sprite.webp"><img src="docs/images/en/sprite.webp" alt="Sprite animation of a knight walking"></a><br><b>Sprite animation</b><br>Frame by frame, with AI fixes for a single frame</td>
<td width="50%" valign="top"><a href="docs/images/en/effect.webp"><img src="docs/images/en/effect.webp" alt="Purple portal shader"></a><br><b>Visual effects</b><br>Shaders and particles with live controls</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="docs/images/en/map-arena.webp"><img src="docs/images/en/map-arena.webp" alt="Round three-lane arena in 3D"></a><br><b>Maps</b><br>Generated from a layout, fully editable in 2D and 3D</td>
<td width="50%" valign="top"><a href="docs/images/en/map-shape.webp"><img src="docs/images/en/map-shape.webp" alt="Map in the shape of Brazil"></a><br><b>Any shape</b><br>Circles, rings, drawings, or a real country</td>
</tr>
</table>

<img src="docs/images/en/library.webp" alt="Asset library with models, materials and skies">

The asset library: free models, materials and skies that become ordinary assets of the project.

The [guide](docs/guide.md) covers every feature in detail.

## Requirements

| | |
|---|---|
| OS | Windows 10/11 (the ComfyUI instance scripts are PowerShell) |
| GPU | NVIDIA, 16 GB of VRAM recommended. Pixel Studio, the sprite editor, sfxr and mesh tools run without a GPU |
| Disk | About 56 GB of models for the 2D essentials, about 195 GB for everything |
| Software | [uv](https://docs.astral.sh/uv/), Node.js 20+, ComfyUI 0.28+ (the one in Comfy Desktop works) |

## Getting started

```powershell
$env:UV_PYTHON_INSTALL_DIR = "$PWD\.python"   # keeps the project's Python inside the repository
uv sync                          # Python 3.12 + all packages
npm install --prefix web
npm run build --prefix web       # builds web/dist, served by the server
uv run forge up                  # ComfyUI instances + API and UI at http://127.0.0.1:8765
```

Then open the **Setup** screen (`/setup`) and choose **Prepare the essentials** to download the models. It lists every tool
and model Asset Forge can use, with its size and state, and resumes interrupted downloads.

`forge up` starts and supervises the ComfyUI instances: 2D/video/audio (`:8188`), Hunyuan3D (`:8189`) and TRELLIS.2
(`:8190`). After changing code, run `uv run forge reload`, which waits for running jobs to finish.

### Command line

```powershell
uv run forge --help
uv run forge pipelines
uv run forge project new my-game --style "16-bit fantasy, warm palette"
uv run forge run 2d.text2d -p my-game -P prompt="a frost sword"
```

### AI agents (MCP)

```powershell
claude mcp add --scope user asset-forge -- "C:\path\to\asset-forge\.venv\Scripts\forge.exe" mcp
```

Agents can create projects, run any pipeline, organize and export assets, validate pixel art and drive the advanced
generation loop. See [Agents (MCP)](docs/guide.md#agents-mcp).

## Languages

The interface is available in **English** and **Brazilian Portuguese**. It follows the operating system by default; change
it under **Options → Server → Language**, or set `FORGE_LANG=en` / `FORGE_LANG=pt-BR`, which also applies to the CLI. Agents
always receive pipeline metadata in English.

English is the source language: strings go through `tr("English text")`, and translations live in
`packages/*/src/*/locales/<language>.json` and `web/src/core/i18n/locales/<language>.json`. See
[docs/i18n.md](docs/i18n.md) to add or fix a translation.

## Repository layout

```
packages/forge_core    projects, versioned assets, job queue, ComfyUI client, API, MCP, CLI, Souls
packages/forge_2d      text → 2D, image → 2D, editing, upscaling, pixelizer, sprite animation
packages/forge_3d      geometry tools, text/image → 3D, textures, rigging and animation
packages/forge_audio   sound effects, music, retro sounds, editing and mixing
packages/forge_vfx     portable shaders and particle systems, with engine export
packages/forge_video   text/image → video, extending, regenerating and editing
packages/forge_pixel   Pixel Studio: deterministic pixel art with validators
packages/forge_map     Maps: top-down map generator/editor and engine exporters
web/                   UI (Vite, React, shadcn/ui); one module per modality in web/src/modalities
comfy/                 dedicated ComfyUI instances, model lists and custom nodes
scripts/               launchers, desktop shortcut and model downloads
docs/                  guide and design notes
```

Each Python package is a uv workspace member and registers its modality through the `forge.modalities` entry point.

## Development

```powershell
uv run pytest                    # no GPU or ComfyUI needed
npm test --prefix web
npm run build --prefix web
```

Code, comments, commit messages and docs are written in English.

## License

The **code** in this repository is under the [MIT license](LICENSE): free for personal and commercial use, modification and
redistribution, as long as the copyright notice is kept.

### About the AI models and third-party tools

The MIT license covers **only the Asset Forge code**. Asset Forge neither includes nor redistributes model weights: `forge`
(the Setup screen, `download_models.py`) downloads each model from its original source, and each comes with **its own
license**, which applies to the model and, in many cases, to what you generate with it. Some of those licenses:

- forbid or limit **commercial use** (or require a paid license above a revenue or user threshold);
- **exclude territories** (for example, the Tencent Hunyuan Community License used by Hunyuan3D does not apply in the
  European Union, the United Kingdom or South Korea);
- are **gated** (you must accept the terms on Hugging Face before downloading, as with the DINOv3 used by TRELLIS.2);
- include **acceptable-use rules** (OpenRAIL licenses, such as SDXL's).

| Feature | Models used |
|---|---|
| 2D images and editing | Z-Image Turbo, Qwen-Image 2.1 (non-commercial), Qwen-Image-Edit 2511, SDXL base 1.0 |
| 3D | Hunyuan3D 2.0 MV / 2.1 (shape and PBR texture), TRELLIS.2 + DINOv3 |
| Video and animation | Wan 2.2 (TI2V 5B, I2V 14B) and acceleration LoRAs |
| Audio | Stable Audio 3, ACE-Step 1.5 |
| Upscaling and background removal | SeedVR2, 4x-UltraSharp (non-commercial), BiRefNet, Lucida |
| LLMs | local models through Ollama (e.g. Qwen3) and, optionally, the Claude API (Anthropic terms) |
| Engine | ComfyUI (GPL-3.0) and third-party custom nodes (their own licenses), running as separate processes |
| 3D animations | Universal Animation Library (Quaternius, CC0), which you download separately |

**Before using a generated asset commercially, read the current license of the model that generated it** on its official page
(the model card on Hugging Face or the author's site). Licenses change between versions, and this list is only a starting
point, not legal advice. Asset Forge and its authors give no warranty about rights in the models or in the generated
assets; whoever generates them is responsible for their use.
