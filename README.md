# Asset Forge

*[Português (Brasil)](README.pt-BR.md)*

A **local** game asset generator built on [ComfyUI](https://github.com/comfyanonymous/ComfyUI). It covers **2D** (including
pixel art and sprite animation), **3D**, **audio**, **VFX** and **video**, with three interfaces over the same core: a
**web UI**, a **CLI** and an **MCP server** for AI agents such as Claude Code.

> **Status: functional alpha.** Developed and tested on Windows 11 with a 16 GB NVIDIA GPU. Expect rough edges elsewhere.

## Highlights

- **Projects with a global style** that every generation inherits, versioned assets with lineage, folders and categories.
- **2D:** text/image → 2D, editing, upscaling, background removal, sprite sheets, tiles, seamless textures, normal maps, atlases.
- **Sprite editor** with layers, frames, palettes, tilemaps, selections and effects; opens `.aseprite`, `.pxo`, PSD and KRA.
- **Pixel Studio:** deterministic pixel art (no AI) with a locked canvas, pivot and palette, plus acceptance validators.
- **Maps:** a top-down map generator and editor (terrain, paths, regions, rule-based scatter, fill from a prompt) that
  exports to Godot, Unity, Unreal and Tiled. See [docs/maps.md](docs/maps.md).
- **3D:** text/image → 3D (Hunyuan3D 2.1, TRELLIS.2), mesh editing, UVs, PBR textures, rigging and animatable characters.
- **Audio:** sound effects, music, retro sounds (sfxr), editing and mixing.
- **VFX:** portable GLSL shaders and particle systems, exported to Godot, Unity and XNA/tModLoader.
- **Video:** text/image → video (Wan 2.2), extending, regenerating sections and editing.
- **Advanced generation:** Claude reviews the previews and asks for adjustments until the result meets the brief.
- **Creator Souls:** reusable style and references drawn from a collection.
- **Connected tools:** one click to import into an Unreal Engine 5 project, edit in Blender and bring back, or rig in Mixamo and AccuRIG.
  See [docs/connected-tools.md](docs/connected-tools.md).
- A job queue with history, retries and an assistant that diagnoses failed jobs.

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
