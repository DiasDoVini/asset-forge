# Asset Forge guide

A **local** game asset generator that uses [ComfyUI](https://github.com/comfyanonymous/ComfyUI) as the engine for the
AI models. It covers **2D** (including pixel art and sprite animation), **3D**, **audio**, **VFX** and **video**, with
three interfaces on the same core: **CLI**, **MCP** (for AI agents, such as Claude Code) and **web UI**.

Main features: projects with a global style inherited by every generation, versioned assets with lineage, a job queue
with history, advanced generation (Claude reviews the previews and asks for adjustments), Creator Souls (reusable style
and references) and export to engines (Godot, Unity, XNA/tModLoader).

## Table of contents

- [Repository structure](#repository-structure)
- [Setup](#setup)
- [Concepts](#concepts)
- [CLI](#cli)
- [Organization: folders and categories](#organization-folders-and-categories)
- [Importing external files](#importing-external-files)
- [Asset library (free ready-made assets)](#asset-library-free-ready-made-assets)
- [Sprite editor (layers and frames)](#sprite-editor-layers-and-frames)
- [Project chat (generate by talking)](#project-chat-generate-by-talking)
- [AI Assistant (failed jobs)](#ai-assistant-failed-jobs)
- [Workflows in ComfyUI](#workflows-in-comfyui)
- [Textures, 2D lighting and atlas](#textures-2d-lighting-and-atlas)
- [Slicing sprites from a sheet (`2d.slice`)](#slicing-sprites-from-a-sheet-2dslice)
- [Sprite animation (2D)](#sprite-animation-2d)
- [Animatable 3D characters](#animatable-3d-characters)
- [Characters by parts](#characters-by-parts)
- [Advanced generation (generate → Claude reviews → adjust)](#advanced-generation-generate--claude-reviews--adjust)
- [Audio (`forge_audio`)](#audio-forge_audio)
- [VFX (`forge_vfx`)](#vfx-forge_vfx)
- [Video (`forge_video`)](#video-forge_video)
- [Pixel Studio (`forge_pixel`)](#pixel-studio-forge_pixel)
- [Maps (`forge_map`)](#maps-forge_map)
- [Adult content (18+)](#adult-content-18)
- [Creator Souls (references reusable across projects)](#creator-souls-references-reusable-across-projects)
- [Job history](#job-history)
- [Connected tools (Unreal, Blender, Mixamo)](#connected-tools-unreal-blender-mixamo)
- [Agents (MCP)](#agents-mcp)
- [Desktop shortcut](#desktop-shortcut)
- [Web UI](#web-ui)
- [3D](#3d)
- [Extending](#extending)
- [Tests](#tests)
- [License](#license)

## Repository structure

```
packages/forge_core    projects, versioned assets, job queue, ComfyUI client, API, MCP, CLI, Souls
packages/forge_2d      text→2D, text→pixel, image→2D, edit, enhance, background removal, pixelizer, sprite animation
packages/forge_3d      geometry (simplify, lowpoly, print, split…), text/image→3D, textures, rig and animation
packages/forge_audio   SFX, music, retro sounds (sfxr), editing and mixing
packages/forge_vfx     portable shaders (GLSL) and particle systems, with export to engines
packages/forge_video   text/image→video (Wan 2.2), extension, segment regeneration and editing
packages/forge_pixel   Pixel Studio: deterministic pixel art (no AI), with acceptance validators
packages/forge_map     Maps: top-down map generator/editor with Godot, Unity, Unreal and Tiled export
web/                   UI (Vite + React + shadcn/ui); modules in web/src/modalities/<name>
comfy/                 dedicated ComfyUI instances (Hunyuan3D :8189, TRELLIS.2 :8190), models and custom nodes
scripts/               launch.ps1, comfy-desktop.ps1, install-shortcut.ps1, download_models.py
branding/              app icon
BACKLOG.md             requests registered for later
```

Each Python package is a member of the uv workspace and registers its modality in the `forge.modalities` entry point.
Specific documentation: [`packages/forge_3d/README.md`](../packages/forge_3d/README.md) (3D pipelines, animation and
configuration) and [`comfy/README.md`](../comfy/README.md) (dedicated ComfyUI instances).

## Setup

Requires [uv](https://docs.astral.sh/uv/), Node 20+ and ComfyUI ≥ 0.28 (the Comfy Desktop one works).

```powershell
$env:UV_PYTHON_INSTALL_DIR = "$PWD\.python"   # project Python inside the repo (see the note below)
uv sync                          # Python 3.12 + all packages
npm install --prefix web
npm run build --prefix web       # generates web/dist, served by the server
uv run forge up                  # EVERYTHING: ComfyUI (8188/8189/8190) + API and UI at http://127.0.0.1:8765
```

**A single instance** (2D and 3D together, a single `projects_dir`). Use `forge up`, which:
- starts and **monitors** the ComfyUI instances: desktop :8188 (2D), 3d :8189 (Hunyuan3D) and trellis :8190 (TRELLIS.2).
  They are separate processes because they have incompatible dependencies. Instances that are already running are
  adopted, and the ones that go down are restarted. Logs in `.logs/`;
- runs the server under supervision. After changing code: `uv run forge reload` (or `forge reload --build-web`, or the
  **Reload server** button in the UI). It waits for running jobs to finish and restarts with the current code.

Standalone commands: `forge serve` (server only), `forge comfy up` (ComfyUI instances only), `forge comfy instances` (status)
and `forge comfy start <name>`.

**Setup and downloads** (sidebar, `/setup`): lists everything Asset Forge uses and its state on this machine.
- **Tools and accounts**: Ollama, FFmpeg, Git and uv (installed through `winget`), Sculta (modeling by script), Hugging Face token (pasted and
  checked on the screen) and the Claude credential (optional).
- **ComfyUI**: Comfy Desktop (link), the Hunyuan3D and TRELLIS.2 instances (they run `comfy/install*.ps1`), the
  TRELLIS.2/DINOv3 weights and the Hunyuan3D PBR texture conversion.
- **Models per feature**: images (Z-Image), editing (Qwen-Image-Edit), upscale/background, video 5B and 14B, audio, HQ audio,
  3D, multi-view 3D and SDXL.
  - Files go to ComfyUI's shared folder: `FORGE_MODELS_DIR`, otherwise the one in `extra_model_paths.yaml`,
    otherwise Comfy Desktop's.
  - The screen compares each file's size with the expected one: a cut-off download shows up as incomplete and resumes
    where it stopped.
- **Local LLMs**: Ollama models (Qwen3.8 27B recommended).
- **Set up the essentials** downloads and installs everything marked as essential that is still missing.
- Tasks run in the background, with progress, log and cancel.

API:
- `GET /api/setup`
- `POST /api/setup/items/{id}/install`
- `GET|DELETE /api/setup/tasks`
- `GET /api/setup/tasks/{id}` (with log)
- `POST .../cancel`
- `POST /api/setup/hf-token`

**Options screen** (gear in the sidebar, `/options`):
- **ComfyUI**: the state of each instance (online, loading, starting, stopped, not installed, with the install
  command), ComfyUI and PyTorch version, GPU and VRAM usage, RAM, queue and PID.
  - **Start**, **Stop**, **Restart**, **Free VRAM** (unloads the models) and **Cancel queue** buttons, plus
    **Start all**, a link to the ComfyUI interface and the live **log**.
  - **Keep alive** says whether the `forge up` supervisor brings the instance back up when it goes down. **Stop** turns
    that off, so it does not come back by itself. The combination is kept in `.logs/comfy-control.json`, and the
    supervisor writes its own state to `.logs/comfy-supervisor.json`.
  - Instances started from here stay up when the server reloads. Stopping or restarting while a generation is in
    progress asks for confirmation.
- **Models & LLMs**: what runs outside ComfyUI.
  - **Ollama** (prompt assistant): version, downloaded models (size, quantization, VRAM in use), catalog
    (Qwen3.8 27B, Qwen3 8B, Qwen3 8B abliterated) with download and progress, **Unload** (frees VRAM),
    **Delete** and the **assistant model** (automatic or fixed, saved in `settings.json` next to `projects/`).
  - It also shows the **vision** model used to check 18+ projects and Souls (Ollama), and **Claude** (API) for
    advanced generation, AI VFX and `3d.animate`.
  - Audio uses the 2D ComfyUI; sfxr and audio editing use no model.
- **Server**: address, start time, pipelines, running jobs, **Reload server**, folders (with copy) and the
  `FORGE_*` variables in use.
- **Editor**: sprite editor shortcuts and clearing the preferences stored in the browser.

API: `GET /api/system`, `GET /api/comfy/instances[/{name}]`, `POST /api/comfy/instances/{name}/start|stop|restart|free|interrupt`
(`stop`/`restart` accept `{"force": true}`), `PUT .../autostart` and `GET .../log?lines=N`.

> **Note (Windows + Claude desktop app):** the app virtualizes `%APPDATA%`. A Python installed by uv from
> inside the app in `AppData\Roaming\uv\python` does not exist outside it, and the `.venv` fails in your terminal with
> "No Python at …". That is why the base Python lives in `.python\` inside the repository (`UV_PYTHON_INSTALL_DIR`).
> If the error shows up: install with the variable above (`uv python install 3.12.14`) and point the `home` in
> `.venv\pyvenv.cfg` to `.python\cpython-3.12.14-windows-x86_64-none`.

Models used by 2D (ComfyUI models folder; all with native nodes, no custom nodes):

| Use | File | Folder |
|---|---|---|
| Text→2D | `z_image_turbo_bf16`, `qwen_3_4b`, `ae` | diffusion_models, text_encoders, vae |
| Image→2D / Edit | `qwen_image_edit_2511_fp8mixed`, `Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16`, `qwen_2.5_vl_7b_fp8_scaled`, `qwen_image_vae` | diffusion_models, loras, text_encoders, vae |
| Background removal | `birefnet` | background_removal |
| Enhance | `4x-UltraSharp`, `seedvr2_3b_fp8_e4m3fn`, `seedvr2_ema_vae_fp16` | upscale_models, diffusion_models, vae |

The names can be changed per project in `project.yaml → 2d.models` (keys in `forge_2d/graphs.py:DEFAULT_MODELS`).

Environment variables: `FORGE_PROJECTS_DIR` (default `~/AssetForge/projects`), `FORGE_COMFY_URL`
(default `http://127.0.0.1:8188`), `FORGE_PORT` (8765), `FORGE_PROJECT` (the CLI's default project),
`FORGE_COMFY_IDLE_TIMEOUT` (seconds a workflow may run without any progress before the job gives up, 1800; waiting behind
other prompts does not count), `FORGE_COMFY_MAX_WAIT` (limit on the total wait, 21600), `FORGE_HOST` (address the server
listens on, `127.0.0.1`) and `FORGE_ALLOWED_HOSTS` (see below).

**Access to the API.** There is no login: whoever reaches the port controls Asset Forge, so by default it only listens on
this computer. To keep websites open in the browser from using it, the server answers 403 to:

- requests whose `Host` is not `localhost`, `127.0.0.1`, `[::1]` or the address it listens on (with `0.0.0.0`, any IP address
  and the computer's name). For another name (reverse proxy, VPN, custom DNS), list it in `FORGE_ALLOWED_HOSTS`,
  comma-separated and without port: `FORGE_ALLOWED_HOSTS=forge.home.lan,my-pc.example.ts.net`;
- requests that change something, and websockets, coming from a page of another origin (`Origin`/`Sec-Fetch-Site`),
  including other ports of this computer, except the Vite development server (:5173).

The CLI, MCP and scripts do not send those headers and are not affected.

A job that is cancelled, times out or dies takes its prompt out of ComfyUI: it is deleted from the queue, or interrupted
if it is the one running; prompts from other programs are left alone. TRELLIS only notices an interrupt at the end of the
current sampling, so the GPU stays busy until then (the job says so).

## Concepts

- **Project**: a folder with `project.yaml`. It holds the **global style** (prompt, negative, system prompt
  for agents, palette, LoRAs, reference images in `refs/`) and per-modality blocks (`2d:`, `3d:`).
  Every generation inherits the style.
- **Asset**: `assets/<slug>/vNNN/` with the files and an `asset.json` (pipeline, prompt, seed,
  params, `parent`). Versions are immutable. Editing creates `v002`, `v003`… and the lineage is recorded.
  Reference: `slug` (latest version) or `slug@v003`.
- **Pipeline**: an operation registered by a modality (`2d.text2d`, `3d.simplify`…). It takes validated params
  (pydantic) and writes the new version. GPU jobs run one at a time; CPU ones run in parallel.

Example `project.yaml`:

```yaml
name: My Game
style:
  prompt: 16-bit pixel art, dark fantasy, muted palette, side view
  system_prompt: Items seen from the side at 45°. Weapons point up and to the right.
  palette: ['#1a1c2c', '#5d275d', '#b13e53', '#ef7d57', '#ffcd75']
  refs: [ref_hero.png]
2d:
  pixel_art: true          # pixelizes every output by default
  pixel: {size: 32, colors: 16, outline: '#1a1c2c', scale: 1}
  transparent: true
```

## CLI

```powershell
uv run forge project new my-game --style "16-bit pixel art, dark fantasy"
uv run forge project set -p my-game 2d.pixel_art=true 'style.palette=["#1a1c2c","#b13e53"]'
uv run forge project add-ref -p my-game hero.png

uv run forge pipelines                      # lists everything
uv run forge describe 2d.edit               # parameters
uv run forge run 2d.text2d -p my-game -P "prompt=frost sword" -P asset_type='"object"'
uv run forge run 2d.text2pixel -p my-game -P "prompt=health potion" -P pixel_size=24
uv run forge run 2d.text2d -p my-game -P "prompt=shop sign that reads 'POTIONS'" -P engine='"qwen-image-2.1"'
uv run forge run 2d.image2d -p my-game -i photo.jpg
```

**Text → 2D engines** (`engine`, or `2d.engine` in project.yaml):
- `z-image` (default): Z-Image Turbo, fast.
- `qwen-image-2.1`: **Qwen-Image 2.1 Turbo**, Alibaba's Sep/Oct 2026 image model, with 8 steps and int8 (~7 GB),
  plus the Qwen3-VL 8B encoder. It is better with text written in the image, composition and lighting.
- `qwen-image-2.1-full`: the base version of Qwen-Image 2.1, with 25 steps.

Qwen-Image 2.1 uses the native nodes `TextEncodeQwenImage21`/`QwenImage21Cache`, which require ComfyUI 0.38 or
newer:
- The pipeline automatically looks for a running instance with those nodes and the files. The TRELLIS one works:
  `install_trellis.ps1` now points it to the shared models folder, without making it the default.
- The models are in Setup > "2D images — Qwen-Image 2.1".
- Transparent background still goes through BiRefNet. The model's native transparency (RGBA) is not used yet.

The 2D, audio, video and VFX pipelines use the configured ComfyUI (:8188) only if it can see the required models.
If it cannot, they use another running Asset Forge instance that can (`forge_core/comfy_select.py`), and the job log
says which instance it used and why. This covers a freshly installed Comfy Desktop, which starts with its models folder
empty. In Setup, **Connect models folder** writes an `extra_model_paths.yaml` next to the Desktop's `main.py`,
and after a restart it sees the shared `comfy-models` folder.

Right before a workflow is queued, its nodes and model files are compared with what that ComfyUI reports
(`/object_info`); the job then fails with the names of what is missing instead of ComfyUI's validation JSON.

```powershell
uv run forge run 2d.edit -p my-game -i frost-sword -P "instruction=make the blade red"
uv run forge run 2d.enhance -p my-game -i frost-sword -P 'method="seedvr2"' -P scale=2
uv run forge run 2d.pixelize -p my-game -i frost-sword -P size=32 -P 'outline="#1a1c2c"'
uv run forge asset list -p my-game
uv run forge asset show frost-sword --versions -p my-game --json
```

Every command accepts `--json`. On error, the output is `{"error": "..."}` with exit code 1.

## Organization: folders and categories

- **Folders** (hierarchical, e.g. `Characters/Knight`, `Items/Weapons`) group everything for the same object or character.
- **Categories** (one per asset, with a color; editable in the Style tab) are used for filtering.
- They apply to all versions of the asset and are stored in `assets/<slug>/_meta.json`. Empty folders and categories go in `project.yaml`.
- **Derived assets inherit** the input's folder and category: animations, views, edits that become another asset, image→3D…
  Organize the character once and the rest falls into place.
- UI:
  - folder tree with counts; create, rename/move and remove (assets move up to the parent folder, nothing is deleted);
  - subfolders appear as cards;
  - drag assets onto a folder;
  - multiple selection (checkbox or Ctrl+click) with "Move to" and "Category";
  - category filter;
  - folder and category also in the asset detail and in the Generate form.

```powershell
uv run forge folder list -p my-game
uv run forge asset move knight knight-walk -p my-game --folder "Characters/Knight" --category character
uv run forge run 2d.text2d -p my-game -P "prompt=goblin" --folder "Enemies/Goblin" --category enemy
uv run forge asset list -p my-game --folder Characters -r
uv run forge folder rename "Characters/Knight" "Heroes/Knight" -p my-game
```

MCP: `list_folders`, `organize_assets`; `run_pipeline`, `import_file` and `list_assets` accept `folder`/`category`.

## Importing external files

Any format Asset Forge produces can be imported into a project (UI: **Import…** in the gallery, or drop files;
with **Shift** when dropping, it opens the dialog with each format's options). Each modality registers
`Importer`s (`Modality(importers=[...])`, contract in `forge_core/pipeline.py`) that write the same files as its
pipelines, so the viewer, editors and exporters work the same. The original file is kept as `source`.

| Importer | Extensions | Result |
|---|---|---|
| `2d.aseprite` | `.aseprite`, `.ase` | animation (layers, opacity, blend modes, linked cels, tags, durations); 1 frame becomes an image |
| `2d.animated_image` | `.gif`, `.apng`, animated `.png`/`.webp` | animation with each frame's duration |
| `2d.spritesheet` | PNG/WebP/JPG… with grid options | animation: grid (columns/rows or size, margin, spacing), islands (`mode=auto`), rectangles or the Aseprite/TexturePacker JSON next to it |
| `2d.image_convert` | BMP, TIFF, TGA, PSD, ICO, DDS, static GIF… | PNG |
| `2d.zip_frames` | `.zip` | PNG sequence, sheet + JSON or an `.aseprite` inside the ZIP |
| `2d.pixelorama` | `.pxo` (Pixelorama 1.x) | flattened animation (layers, opacity, modes, clipping mask, frames, tags) |
| `2d.krita` | `.kra` | image (the file's `mergedimage.png`) |
| `3d.mesh` | GLB, glTF, OBJ, STL, PLY, OFF, 3MF | `model.glb` + topology in `extra.mesh` |
| `3d.rigged` | FBX, BVH, DAE, USD, BLEND | character, animations for an existing character, or mesh (needs Blender; see [connected-tools.md](connected-tools.md)) |
| `audio.import` | WAV, FLAC, OGG, MP3, Opus, AIFF | 24-bit `audio.wav` + waveform + spectrogram |
| `video.import` | MP4, WebM, MOV, MKV, M4V | H.264 MP4 + poster (needs ffmpeg) |
| `vfx.shader_import` | `.glsl`/`.frag` with `vec4 effect(vec2 uv)`, `shader.json` | compiled shader + preview |
| `vfx.particles_import` | `particles.json` | particle system + preview |

Regular PNG/JPG/WebP come in as they are. **Layered**: through the gallery, `.pxo`, `.psd` (8-bit RGB) and `.kra` (8-bit
RGBA, with keyframes) are read in the browser and become `.aseprite` with layers, groups, opacity and blend modes, which the
sprite editor opens; whatever cannot be read in layers comes in flattened by the server. **Aseprite** is also exported (`2d.aseprite`: animation with tags or a
1-frame image), and `2d.sheet` carries the animation's tags into the JSON.

```powershell
uv run forge asset formats                                   # importers and options
uv run forge asset import hero.aseprite -p my-game
uv run forge asset import sheet.png -p my-game -O columns=8 -O rows=4 -O fps=12
uv run forge asset import islands.png -p my-game -O 'mode="auto"'
```

MCP: `import_file(..., options={...})` and `list_import_formats`. API: `POST /api/projects/{slug}/assets` with the
`options` field (JSON) and `GET /api/import/formats`.

## Asset library (free ready-made assets)

**Asset library** in the sidebar searches free sources from inside the tool. What you add becomes an ordinary asset of the
project (editable, versioned, exportable), with its source, author, license, address and date recorded.

| Source | What | License | How |
| --- | --- | --- | --- |
| [Poly Haven](https://polyhaven.com) | realistic models, PBR materials, skies (HDRI) | CC0 | search and add |
| [ambientCG](https://ambientcg.com) | PBR materials, skies | CC0 | search and add |
| [KayKit](https://github.com/KayKit-Game-Assets) (GitHub) | low-poly packs with one shared look | CC0 | search and add |
| Kenney, Quaternius, KayKit on itch.io, OpenGameArt, Freesound, Sonniss, Poly Pizza, Smithsonian 3D, Sketchfab, Fab | models, sprites, UI, sounds | varies | open the page, download it yourself, import the file |

The last group has no official way in for programs, needs an account, or limits its API to non-commercial use, so the tool only
links to it. In **Import a pack**, drop the `.zip` you downloaded: the author and the license are recognised from its files,
you confirm them, and each model, material, sky, sound or image becomes an asset in a folder (up to 200 at a time).

- **Collections** group pieces that look alike (low-poly fantasy, realistic medieval…). *Use this style in the project* copies
  the look into the project style, so what you generate with AI for the gaps follows it.
- **Materials** work wherever a `2d.material` does (terrain layers of the maps, 3D texturing), and
  `library.apply_material` covers a model without needing UVs. **Skies** can light the 3D viewer (palette button) and open in
  their own viewer. Both export to Unreal, Unity and Godot with a script or resource that sets them up.
- Files are downloaded only when you click (or an agent adds an item), from a fixed list of addresses, with a size limit and
  the hash of the source checked when it publishes one. They are kept in `library-cache` next to the projects folder
  (`FORGE_LIBRARY_DIR` changes it); **Import a pack** shows its size and clears it.
- Draco-compressed models are not supported.

**Licenses and credits** lists what each project uses from other people and from AI models, warns about non-commercial or
unknown licenses, and lets you record the source of a file you imported by hand. It writes `THIRD_PARTY.md` or `CREDITS.txt`,
and exports that produce a zip or a folder carry the credits of their asset. It is a record, not legal advice.

Agents have `library_search`, `library_add` and `license_report`, and are told to look for a ready asset before generating one.

## Sprite editor (layers and frames)

**Sprite** tab of 2D images and animations, and a **New sprite** button in the gallery. It is an Aseprite/Pixelorama-style editor
(see the parity plan in [pixel-editor-parity.md](pixel-editor-parity.md)):
- **Layers**: visibility, lock, rename (double-click), opacity, 14 blend modes, groups (nestable, with inherited
  visibility and opacity), move up/down, duplicate, merge down.
- **Timeline**: frames × layers (● cel with content, ○ empty, bar = linked cels), duration per frame,
  insert/duplicate/duplicate linked/delete/move (buttons or dragging the number), link/unlink cels, **tags** with color,
  direction (forward, reverse, ping-pong) and repeats, **play** (everything or one tag) and **onion skin** (frames before in
  red and after in blue, amount and opacity).
- **Tools** (the context bar shows only the current tool's options):
  - pencil with **pixel-perfect** and **stabilizer**, eraser; Shift+click draws a line from the last point;
  - square, circle, horizontal/vertical line brushes, from 1 to 64 px;
  - **inks**: simple, alpha compositing, copy alpha+color, lock alpha and **shading** (walks along the palette ramp:
    left lightens/advances, right goes back);
  - horizontal, vertical or both-way **symmetry**, with movable axes (including in the middle of a pixel);
  - line, Bézier **curve** (endpoints and then the 2 controls), rectangle and **ellipse** (outline/filled, Shift =
    proportional), **polygon** (clicks; Enter/double-click closes) and **contour** (freehand, fills on release);
  - contiguous or global **paint bucket**, with tolerance and comparison on the layer or on all layers;
  - linear/radial **gradient** from the primary to the secondary color, with 2×2/4×4/8×8 Bayer or smooth dithering, optionally
    only where there are already pixels;
  - eyedropper (current layer or composite) and move cel content.
  - Primary (left button) and secondary (right) color with alpha; project palette (or DB16).
- Shortcuts (as in Aseprite; **configurable** from the keyboard icon in the editor, with conflicts highlighted): B pencil, E eraser, G bucket, Shift+G gradient, I eyedropper, L line, Shift+L curve,
  U rectangle, Shift+U ellipse, D contour, Shift+D polygon, V move (U/Shift+U again toggles filled), X swap
  colors, [ ] brush, , . frame, Enter play, F3 onion, Alt+N / Alt+D frame, Shift+N layer, Ctrl+Z/Y, Ctrl+S, Esc
  cancels curve/polygon, space or middle button to pan the view, wheel to zoom.
- **Selection** (M rectangle, Shift+M ellipse, Q lasso, Shift+Q polygonal lasso, W magic wand, Shift+W by color; tolerance and
  layer/composite): Shift adds, Alt subtracts, Shift+Alt intersects; Ctrl+A all, Ctrl+D none, Ctrl+Shift+I invert.
  Painting is restricted to the selection; Del erases the selected area.
- **Copy/paste and transform**: Ctrl+C (Ctrl+Shift+C copies the composite), Ctrl+X, Ctrl+V (also pastes images from
  other programs); the floating selection moves by dragging, scales with the handles (Shift keeps the proportion) and rotates from
  outside the corners (Shift: 15° steps) with **RotSprite** (rotates without blurring or inventing colors) or nearest
  neighbor; X/Y/W/H/angle editable, flip and ±90°; Enter applies, Esc cancels; Ctrl+T lifts the selection.
- **Sprite menu**: canvas size (with anchor), scale sprite, trim to content, crop to selection, flip and
  rotate 90°/180°, on all layers and frames, keeping linked cels.
- **Sprite palette** (side panel): left = primary color, right = secondary, Shift = range; edit
  color/hex/alpha (in indexed mode the pixels of that color change along with it), add, remove, move, sort (hue, brightness,
  saturation), ramp between the endpoints, extract the sprite's colors, reduce to 4–64 colors (median cut in OKLab),
  ready-made palettes (PICO-8, DB16, DB32, Endesga 32, Game Boy, Sweetie 16, 1-bit), use/save the project palette and
  import/export **.gpl, .pal (JASC and RIFF), .hex, .txt (Paint.NET), .ase (Adobe), PNG and .aseprite**.
- **Color menu**: **RGB, Indexed** (with or without Bayer dithering) **or Grayscale** mode — in indexed only
  palette colors are allowed, in gray only shades of gray, and the `.aseprite` comes out in 8/16 bits as in Aseprite; adjustments with a live
  preview on the canvas (hue/saturation/brightness, brightness/contrast, invert, desaturate, posterize, replace color,
  outline outside/inside, drop shadow, gradient map, fit to palette) on the cel, the layer or the sprite,
  respecting the selection.
- **Tilemaps**: a new tilemap layer (▦ button in the layers) or "Convert to tilemap" (slices by the sprite's grid and
  reuses identical tiles). In **Tiles** mode (Tab toggles), pencil/eraser/bucket/eyedropper place and pick tiles from the
  tileset panel; in **Pixels** mode, painting becomes tile editing — *Auto* creates/reuses tiles, *Manual* changes the
  tile in all copies. Color adjustments on a tilemap layer change the tiles. Exports the tileset as PNG and the map for
  **Tiled** (.tmj). Goes into the `.aseprite` as in Aseprite 1.3 (and the server reads it).
- **Slices** (Shift+C): drag to create, click to select and drag to move; name, color, **9-slice** and
  **pivot** in the panel. They go into the `.aseprite` and the sprite sheet JSON (Aseprite format).
- **View menu**: **tiled** mode (repeat horizontally, vertically or both, and painting wraps around the edges), configurable
  grid (saved in the `.aseprite`) with **snapping** of selection, transform and slices, **rulers and guides** (drag from the
  ruler; dragging back onto the ruler deletes), **reference image** (file or project asset, opacity, scale, on
  top/below, Alt+drag moves) and **floating preview** (draggable, own zoom, plays the animation, respects tiled).
- **Layer effects** (side panel, non-destructive as in Pixelorama): outline with thickness, shadow, hue/
  saturation/brightness, brightness/contrast, invert, desaturate, posterize, gradient map, replace color and fit to palette,
  in order, toggleable and with live parameters; **clipping mask** (the layer only shows where the one below has
  pixels). They go into the `.aseprite` and the server composes the same way (`forge_2d/effects.py`). Merge down applies the effects.
- **Drawing while the animation plays**: the stroke stays on the frame where it started or, with **✎ every frame** in the timeline,
  continues on every frame that passes.
- **Text** (T): built-in 3×5 pixel font, Google Fonts pixel fonts (Silkscreen, Pixelify Sans, Press Start 2P,
  VT323, Tiny5, Jersey 10), any loaded .ttf/.otf or system font, always without antialiasing; it comes in as a
  floating selection to position.
- **Save version** writes an `.aseprite` with everything (layers, groups, links, tags) as a new asset version: the server
  generates the animation (or image, if it has 1 frame) and keeps the `.aseprite` as the source, from which the editor reopens with the layers.
  **.aseprite** downloads the file to open in Aseprite.

## Project chat (generate by talking)

**Chat** tab of each project. You ask in natural language ("create a blue potion icon", "now in 32px pixel art",
"remove the chest's background") and a model controls Asset Forge:
- It looks up the pipelines and parameters, runs the jobs through the normal queue (they appear in Jobs and Workflows, with
  origin `chat`), looks at the preview and replies.
- Assets appear in the conversation (image, video or audio, with a link) and stay in the project with a version, like any other.
- **Provider and model per conversation**: local (Ollama; prefer a model with tools, such as Qwen3.8 27B) or Claude
  through the API, with an effort level. The default is set in Options > AI assistant.
- Conversations are stored in `<project>/.forge/chats/`.
- 18+ projects do not send previews to the model.
- You can stop midway, and the job progress shows in the conversation.

## AI Assistant (failed jobs)

The **Diagnose with AI** button appears on jobs with an error (in the queue and in the Jobs tab). The AI reads:
- the error and the log;
- the workflow ComfyUI rejected;
- whether each model mentioned exists on disk and which instances can see it;
- the state of the instances and what is missing in Setup.

It explains the cause, lists the steps and proposes **a fix that the screen applies**: retry, retry with different
parameters, open Setup, or start/restart an instance. The provider and model come from Options > AI
assistant (local or Claude), and can be changed in the dialog itself. The Claude key can be saved there (in `settings.json`) or
come from `ANTHROPIC_API_KEY` / `ant auth login`.

## Workflows in ComfyUI

The **Workflows** menu in the sidebar lists every graph Asset Forge sent to ComfyUI (through the interface, MCP
or CLI), with live state, instance, project/asset, duration, nodes and models. It includes the ones rejected in validation,
with the error.
- **Open in ComfyUI** converts the graph to the node editor's format and opens it on the right instance, through the helper node
  `asset_forge_workflows`, linked into each instance. It only works after restarting the instance.
- You can also download the `.json` (UI or API) and cancel what is queued.

## Textures, 2D lighting and atlas

- `2d.seamless`: makes a texture tile without seams, or generates one from text and makes it tileable. It writes a 3×3 preview and
  the seam measurement before and after.
- `2d.material`: generates height, normal (OpenGL for Godot/Blender, DirectX for Unity/Unreal), AO and roughness from a
  texture, with a lit preview.
- `2d.normalmap`: sprite normal map for Godot's (CanvasTexture) and Unity's (Sprite Lit) 2D lighting.
  - The bevel comes from the transparency (6% of the sprite by default) plus the luminance detail.
  - On animations, it runs frame by frame.
  - On pixel art, normals are quantized to 8 directions.
- `2d.atlas`: packs several assets (or a folder), including each animation frame, into an atlas.
  - Trims transparency, with spacing and edge extrusion.
  - Generates the TexturePacker JSON (Unity with the TexturePacker Importer, Phaser, PixiJS) and a Godot 4 `SpriteFrames` `.tres`
    with the animations and durations.

They run on CPU, with no new models. The research that led to them is in [market-research-2026-10.md](market-research-2026-10.md).

## Slicing sprites from a sheet (`2d.slice`)

**Slice** tab of any 2D image: an editor that shows the sheet with the grid on top.
- **Grid**: columns × rows or cell size, margin and spacing; **Detect grid** finds the grid from the gaps
  between sprites or, in continuous tilesets, from the seams.
- **Automatic**: each island of pixels becomes a slice (with "merge gap ≤ N px" for loose parts).
- **Manual**: drag to draw rectangles; edit X/Y/W/H; Delete removes.
- Click or drag over the cells to select/deselect (empty cells start deselected), name each slice.
- Result: one asset per slice and/or an animation (with preview, FPS, loop, alignment), trim to content and margin.
  Pixels are not resampled. The new assets go in `<sheet folder>/<sheet>-slices` and the slicing is
  recorded in a `spriteset` asset (the marked sheet, `slices.json` and the parts).

```powershell
uv run forge run 2d.slice -p my-game -i hero-sheet -P 'grid={"columns": 8, "rows": 4}' -P animation=true
uv run forge run 2d.slice -p my-game -i items -P 'mode="auto"' -P trim=true
```

## Sprite animation (2D)

A base sprite (character, item…) generates **animations**: `kind: animation` assets with
`extra.base` = source sprite. The hierarchy looks like this:

```
project
└── knight                 base sprite (initial state)
    ├── knight-walk        animation (frames/, animation.json, sheet.png, preview.gif)
    ├── knight-attack
    └── knight-idle
```

- **Generate**: `2d.animate` with a preset (`idle`, `walk`, `run`, `attack`, `jump`, `hurt`, `death`, `cast`,
  `spin`, `float`) and/or a free prompt ("walking forward, side view"), plus the number of frames.
  - `video` method (Wan 2.2 14B i2v + Lightning): generates the motion as video and extracts N evenly spaced frames.
    On loops, it uses first frame = last frame, so the cycle closes.
  - `edit` method (Qwen-Image-Edit): generates pose by pose from the preset's keyframes. It is faster, but the motion is stiffer.
  - Common post-processing: removes the background, aligns the frames (feet on the same line, "in place") and, if the base is
    pixel art, pixelizes everything with the same grid and the base sprite's palette.
- **Edit**: `2d.anim_frame` redoes a frame with AI. `2d.anim_edit` applies non-AI operations (delete, duplicate, move,
  duration, fps, loop, reverse, ping-pong, mirror, replace/insert frame). Each edit creates a new version.
- **Export** (UI "Export", `forge export`, MCP `export_asset`):
  - `2d.gif`: animated GIF with transparency.
  - `2d.sheet`: grid/row/column + JSON in Aseprite or TexturePacker format.
  - `2d.frames`: separate PNGs.
  - `2d.spriteset`: on the base sprite, all of its animations, one row per animation, with tags in the JSON.

```powershell
uv run forge run 2d.animate -p my-game -i knight -P 'preset="walk"' -P frames=8 -P "prompt=walking to the right, side view"
uv run forge run 2d.anim_edit -p my-game -i knight-walk -P 'ops=[{"op":"flip_h"}]' --asset knight-walk-left
uv run forge export knight-walk 2d.sheet -p my-game -P 'layout="grid"' -P columns=4 -o export/
uv run forge export knight 2d.spriteset -p my-game -o export/
```

Models for the video method: `wan2.2_i2v_{high,low}_noise_14B_fp8_scaled` (diffusion_models),
`wan2.2_i2v_lightx2v_4steps_lora_v1_{high,low}_noise` (loras), `umt5_xxl_fp8_e4m3fn_scaled` (text_encoders),
`wan_2.1_vae` (vae), from the Comfy-Org/Wan_2.2_ComfyUI_Repackaged repository.

## Animatable 3D characters

Turns a character concept (image or 3D model) into an asset ready to animate, through the **Character** tab
(images, meshes and rigged characters) or through the pipelines:

1. `3d.character`: the AI (Qwen-Image-Edit) redraws the character in a **T-pose** copying the pose of the library's
   mannequin, without weapons, shields, capes and loose objects (`remove`). Loose clothing can be fitted to the body,
   kept or removed (`loose_clothing`). Each item listed in `extract` (e.g. the staff) becomes a **separate 3D prop**.
   The body is generated again in 3D (`<slug>-char-base`) and goes on to the rig.
2. `3d.character_rig`: straightens the model (generated from a 3/4 view), adjusts the height, cleans the mesh, fits a
   **humanoid skeleton** (Unreal/UAL or Mixamo names, optional fingers), computes smooth weights and applies
   **library animations** retargeted to the character's proportions (basic, combat, social sets or
   single clips; with or without root motion). It plays each clip and points out where the mesh tears (`deformation.json`), and also
   generates the `poses.png` preview.
3. `3d.retarget`: adds more library clips to an already rigged character.

The library is configured in Options › 3D animations: folders with skeleton GLBs + clips, such as Quaternius's Universal Animation
Library 1 and 2 (CC0, `Unreal-Godot` folder; `_RM` files are the root motion versions).

## Characters by parts

The route for a **main character**: `3d.character_parts` (tab **Character by parts** on a concept image) generates the
head and the body apart, so the face gets the detail of a whole model, and joins them into one rigged game character.

| Stage | Steps | What to look at before approving |
|---|---|---|
| References | `head_ref`, `body_ref`, `item_ref:<name>` | same face as the concept, bare neck; empty hands with separate fingers, nothing of the items left on the body |
| 3D parts | `head_3d`, `body_3d`, `item_3d:<name>` | eyes, mouth and ears; hands; the back |
| Assembly | `assembly` | size of the head, neck seam, place and size of each item |
| Finish | `finish` | `poses.png`, `turntable.png`, `face.png` and `report.json` (tears and clipping per clip) |

- The build is known by its asset name and **continues where it stopped**, also after an error. In `review` mode it stops after
  each stage; `approve` the good steps and `redo` the others (another seed). Redoing the head does not touch the body, and
  moving an item only assembles again. `mode: one_shot` goes to the end.
- Every intermediate is an ordinary asset in a folder with the build's name: `<name>-head-ref`, `<name>-body`,
  `<name>-assembled`... The result is `<name>-character`.
- **Items** are only what is held, floats, hangs or sits on top (`hand_r`, `head_top`, `back`, `floating`...). Clothes that hug the
  body come out better as part of it. Each one is generated, skipped, or taken from an existing asset (`asset`).
- **`cape`** is not generated: it is cut to the body and dropped on it with a cloth simulation.
- **The back of the body** is drawn first and given to the 3D generator together with the front (`body.back: draw`); `guess` leaves
  it to the generator. `body.side_views` takes your own pictures. `quality: draft` is faster, for trying ideas.
- **Long hair**: set `body.hair_up`, so the hair of the body reference does not melt into the shoulders. The reference instructions
  do not name hair, beard or gloves on purpose: the image editor adds what it reads. Use `notes` when one gets lost.
- **Memory**: both ComfyUI instances together can take the whole memory of a 64 GB PC. If TRELLIS.2 goes down during a build,
  close what is not needed and run the same build again.
- **Rig**: Unreal mannequin bone names and fingers, `weapon_r`/`weapon_l` in the hands, chains of bones for cape, skirt and long
  hair, whose motion is baked into the clips. Files: `SK_<Name>.glb` and `SK_<Name>_LOD1.glb`... in meters.
- **Blender** 4.2 or newer (optional, found by itself or through `FORGE_BLENDER`) does the cloth simulation, the skin weights and the
  previews. Without it the cape has a simpler shape, the weights are computed in Python and there are no renders.

```bash
uv run forge run 3d.character_parts -p my-game -a royal-knight -i knight-concept --params '{"cape": {"color": "#8a1f2b"}, "items": [{"name": "sword", "slot": "hand_r"}]}'
uv run forge run 3d.character_parts -p my-game -a royal-knight --params '{"approve": ["body_ref"], "redo": ["head_ref"]}'
```

The stages are also pipelines of their own: `3d.character_ref`, `3d.character_assemble` and `3d.character_finish`.

## Advanced generation (generate → Claude reviews → adjust)

An iterative loop for demanding results:
1. The asset is generated.
2. The critic reviews the **previews** (in 3D, renders from several angles) against the brief, the criteria and the references.
3. The critic gives a score (0–10) and picks the **next action** from a catalog (edit, regenerate, retexture…).
4. Repeats until the target score is reached, the critic accepts, or the iteration limit is hit.

Each iteration becomes a version of the same asset.

- **Automatic critic**: Claude Opus 5.5 through the API (`forge_core/critic.py`). It receives images of the previews and of the
  references and returns structured JSON; invalid actions go back to it to be corrected. It needs an SDK credential:
  `ANTHROPIC_API_KEY` or a profile from `ant auth login`. Without it, the session falls back to manual review.
  Model/effort: `FORGE_CRITIC_MODEL`, `FORGE_CRITIC_EFFORT`.
- **Manual critic / agent**: the session pauses at each iteration. The reviewer is you, in the **Refine** tab, or
  Claude Code through MCP: `refine_start(critic="agent")` returns the previews as images, and `refine_review(...)`
  applies the review and runs the next iteration.
- Refiners: `2d.asset` (ready) and `3d.model` (3D modality). A modality registers its own in
  `Modality(refiners=[...])`; the contract is in `forge_core/refine.py`.
- Placeholders in the actions' parameters: `$current` (latest result), `$best`, `$reference`, `$references`.
- Sessions are stored in `<project>/.forge/refine/<id>/` and resume if the server restarts.

## Audio (`forge_audio`)

| Pipeline | What it does | Needs |
|---|---|---|
| `audio.sfx` | Text → SFX: impacts, footsteps, spells, UI, creatures, explosions, looping ambiences; several variations per job | Stable Audio 3 small SFX (`quality: high` uses the medium) |
| `audio.music` | Text → Music: style tags, optional lyrics, BPM, key, time signature; `loop` cuts on whole bars | ACE-Step 1.5 turbo |
| `audio.retro` | 8/16-bit sfxr-style sounds (coin, laser, explosion, jump…), instant | CPU only |
| `audio.variation` | Audio → audio: variations or a new timbre keeping the shape | the same models |
| `audio.edit` | Trim, fade, normalize (peak/LUFS), pitch, speed, filters, EQ, reverb, echo, distortion, bitcrush, loop | CPU only |
| `audio.mix` | Mixes layers (impact + whoosh + debris) with offset/gain/pan | CPU only |

Each version writes `audio.wav` (24-bit), `waveform.png` (thumbnail), `spectrogram.png` and variations `var_02.wav…`.
Export with **Audio file** (OGG/WAV/MP3/FLAC, sample rate, mono/stereo, numbered variations, Godot `.import` with loop).
Optional block in `project.yaml`: `audio: {sound: "SFX style", music: "soundtrack style", sample_rate: 48000, sfx_lufs: -16, music_lufs: -14}`.

Models (≈13.5 GB, they go to Comfy's shared folder):

```bash
python scripts/download_models.py audio --list
python scripts/download_models.py audio
```

In the UI: player with waveform (drag to select, space plays), variations, “Keep/Remove selection” and an effects menu.
The `audio.sound` refiner lets Claude review through the waveform + spectrogram.

## VFX (`forge_vfx`)

**Portable shaders.** An effect's code is just `vec4 effect(vec2 uv)` (uv 0..1, origin at the bottom left) using
`uTime`, `uProgress` (one-shots), `uResolution`, `sampleTex(uv)` (input sprite), declared uniforms and the
[prelude](../packages/forge_vfx/src/forge_vfx/glsl/prelude.glsl) (hash, vnoise, fbm, voronoi, rot2, polar, sdCircle, glow…).
The server validates in strict GLSL ES 3.00 on the GPU (moderngl) and exports to **Godot 4** (`.gdshader` canvas_item),
**Unity** (ShaderLab), **XNA/tModLoader** (`.fx`), **GLSL/WebGL2**, **Shadertoy** and plain **HLSL**.

- `vfx.shader`: from the text it picks one of the 16 templates (fire, shield, portal, magic circle, lightning, orb, shock
  wave, explosion, dissolve, outline, hologram, heal, smoke, caustics, sparkles, damage flash) and applies the colors from the
  prompt; with a Claude API key, Claude writes a new shader (recompiles and fixes up to 3×); agents send `code`.
  With a sprite in `input_asset`, it uses effects applied on top of it (dissolve, outline, hologram, flash).
- `vfx.shader_edit`: new values, code, blend/duration or a natural language instruction.

**Particles.** JSON definition (px, origin at the center, y up): emitters with rate/bursts, shapes, direction/spread,
speed, life, gravity, drag, radial/tangential acceleration, turbulence, size curve, color gradient,
embedded textures or `asset:<slug>`.

- `vfx.particles`: 15 presets (campfire, smoke, sparks, explosion, magic, heal, poison, rain, snow, dust, coins,
  impact, fireflies, vortex, confetti) chosen from the prompt, or JSON from Claude/an agent.
- `vfx.particles_edit`: scale, speed, amount, colors, JSON or instruction.
- `vfx.texture`: particle texture with Z-Image (black background → alpha from luminance).

Export: **Flipbook** (sprite sheet + Aseprite JSON, GIF, frames; loops without a jump) for any engine,
**Shader for engine** and **Particles for engine** (Godot `.tscn` with CPUParticles2D; Unity with JSON + editor
script `AssetForgeParticles.cs` → menu *Tools ▸ Asset Forge ▸ Build Particle System*).

In the UI: live WebGL2 preview with uniform controls, a **Code** tab with live compilation, a particle
preview with scale/speed/amount/color and a **JSON** tab. The `vfx.effect` refiner reviews through the frames.

## Video (`forge_video`)

| Pipeline | What it does |
|---|---|
| `video.generate` | Text → video. `ti2v5b`: native Wan 2.2 TI2V 5B (24 fps, up to 720p, ~1 min per 2 s at 480p); `wan14`: Z-Image generates the first frame and Wan 2.2 14B animates it (better motion) |
| `video.animate` | Image → video; optional last frame (interpolates) or `loop` (ends where it starts) |
| `video.extend` | Continues from the last frame and joins at the end |
| `video.regen_segment` | Redoes with AI only the segment between two times or **markers**, keeping the end frames (Wan 14B first-last-frame) |
| `video.edit` | Keep/remove segment, speed, reverse, loop/boomerang, fades, join videos with a transition, audio track (audio assets), resize, fps (with interpolation), markers |
| `video.from_animation` | 2D sprite animation → MP4 |

Each version writes `video.mp4` (H.264), `poster.png` and `video.json` (metadata + markers). Export: MP4, WebM, GIF,
PNG frames or a sprite sheet with Aseprite JSON. Needs ffmpeg (`winget install Gyan.FFmpeg`) and, for TI2V 5B,
`python scripts/download_models.py video` (11.4 GB).

UI editor: timeline with markers (**m** key), selection by dragging or **i**/**o**, frame by frame (←/→),
“Keep/Remove segment”, effects menu, audio track, “Regenerate segment” and “Extend” with a prompt, and “Frame”
(saves the current frame as a 2D image).

## Pixel Studio (`forge_pixel`)

**Deterministic** pixel art, with no ComfyUI or AI: sprites with exact canvas, pivot and safe area, locked palette,
automatic 1 px outline and acceptance validators. The default presets (`head`, `torso`, `limb`, `icon`, `tile`…)
follow a reference platformer game (16 PPU). The project configuration (canvas, pivot, palette, limits) is read with the MCP tool
`pixel_config`, and the result is checked with `pixel_validate`.

| Pipeline | What it does |
|---|---|
| `pixel.map` | Draws a sprite from a pixel map (ASCII text + legend, `asset-forge-pixelmap/1` format); side `R`, `L` (22% darker) or both |
| `pixel.fit` | Fits any image (e.g. a background-free AI render) to the spec's canvas/pivot/palette/outline and also writes the pixel map |
| `pixel.autotile` | From a base tile (16x16 or 11x11), generates the 16 edge variants of the cardinal mask and/or the minimal list, with atlas + JSON and a test map |
| `pixel.poses` | Draws N poses of an enemy, a damage silhouette and a sheet + JSON, validating each pose |
| `pixel.slice` | Slices parts out of a whole image from a slicing JSON and fits each one to the spec |
| `pixel.parallax` | Publishes a parallax layer (640x360, repeats in x) validated against the solid tiles |

The package also includes bone-based character assembly (`rig.py`) and preview utilities (zoom, contact sheet,
onion skin). The acceptance tests are in `packages/forge_pixel/tests/`.

## Maps (`forge_map`)

Top-down game maps: generate one from a template (MOBA, arena, island, highlands, river valley, town, blank) and a
theme, edit it in the browser (objects, paths, regions, sculpting, material painting, symmetric editing), fill it
from a prompt with rule-based scatter, use assets from any project, generate the missing ones in the project style,
and export it to Godot 4, Unity, Unreal Engine 5 and Tiled. See [maps.md](maps.md).

## Adult content (18+)

Each project has the **Adult content (18+)** switch in the Style tab. Only the user turns it on (UI or
`forge project nsfw on --i-am-18 --project <slug>`), with an age confirmation; agents through MCP cannot.

- Regular projects refuse prompts with explicit sexual content.
- 18+ projects accept adult content between adults. **Any reference to minors is always refused**
  (the parameter text and the project style are checked; there is no way to turn it off). Do not use photos of real people.
- In **any** project, requests involving self-harm/suicide, sexual violence and bestiality are refused.
- Hidden safeguards in 18+ projects (`forge_core/safety.py`): a safety prompt is injected into the ComfyUI graph
  (positive “adult characters” on all image/video models; negative against minors/self-harm wherever
  cfg > 1), and **every result goes through a local visual check** (Ollama vision model, e.g. `gemma4:12b`)
  before being saved — if it looks like a minor or self-harm, it is discarded. Without Ollama, 18+ projects do not generate.
- Thumbnails are blurred (click the **18+** badge to reveal); the automatic critic (Claude API) and the previews
  sent to agents via MCP are disabled in those projects — review in the UI.
- `2d.checkpoint` generates with any SD/SDXL/Pony/Illustrious checkpoint + LoRAs you put in
  `models/checkpoints` and `models/loras` (selectors in the UI).
- **Improve prompt** (button in the prompt field) uses a local LLM through Ollama, works offline and in any project,
  respecting the same policy. The model is chosen in this order:
  - `FORGE_LOCAL_LLM`;
  - the one chosen in Options > Models;
  - in 18+ projects, an "abliterated" one;
  - otherwise, the first in the catalog (**Qwen3.8 27B**, from Alibaba, Aug/2026: 256K context, with vision).

## Creator Souls (references reusable across projects)

A **Soul** is a package built from a folder of references (e.g. all of a game's sprites) that gives a
project the visual "soul" of that collection, without training a model:

- **Image RAG**: each reference is indexed by name (a `CATALOG.md`/CSV catalog in the folder, detected automatically),
  category, color and optional caption. For each prompt, the most similar references are fetched (BM25 + pt→en
  synonyms: Portuguese “espada de fogo” → *FieryGreatsword*) and used as a style guide.
- **Derived visual DNA**: palette (k-means), pixel scale (e.g. 2x), typical size per category, outline color
  and a style prompt written by the local vision model (Ollama). All editable.
- **Plugin**: a global library in `<data>/souls/` (`FORGE_SOULS_DIR`), attached to projects in the **Style** tab with a
  strength of 0–1; exports/imports as a `.soul` file.

When attached, the project's effective style gains the Soul's prompt, palette and pixel block. The
**Generate with Soul** pipeline (`2d.soul`) gives the full effect:
- `restyle` (default): generates the content with Z-Image (in the references' orientation — diagonal items etc.) and
  Qwen-Image-Edit redraws it in the style of the 2 most similar references; then pixelizes it with the collection's size, scale and outline.
- `derive`: directly transforms the most similar reference (more faithful to the style, closer to the original).
References can be chosen in the “Soul references” strip of the form, and `soul:<id>/<ref>` works as an
input/reference in any pipeline. `2d.image2d` also uses the Soul's refs when the project has no refs of its own.

```bash
forge soul create MyCollection --from "path/to/SpriteImages"   # ~13k refs in a few minutes
forge soul search mycollection "fire sword"
forge soul attach mycollection -p my-game --strength 0.8
forge soul export mycollection .   # mycollection.soul
```

Agents (MCP): `list_souls`, `soul_search` (with thumbnails), `attach_soul`. Mind the rights: Souls built from third-party
works are for mods/study; for commercial games prefer `restyle` with a lower strength. Phase 2 (planned):
train a LoRA from a Soul.

## Job history

Every job (UI, CLI or MCP) is recorded in `<FORGE_PROJECTS_DIR>/.forge/jobs.db`, with the parameters, logs and error.
The history survives server restarts; jobs that were running when the server went down become "interrupted", and so do
CLI/MCP jobs whose process is gone (or, without a recorded process, that are more than a day old).

- UI: **Jobs** page, with Failed/Done filters and the actions **Retry** (same parameters),
  **Variation** (new seed) and **Edit and retry** (opens the filled-in form).
- CLI: `uv run forge jobs --failed` and `uv run forge retry <job_id> [-P key=value] [--new-seed]`.
- MCP: `list_jobs(failed_only=True)` and `retry_job(job_id, params, new_seed)`.
- API: `GET /api/jobs?status=error,cancelled&project=…`, `POST /api/jobs/{id}/retry`, `DELETE /api/jobs/{id}`.

## Connected tools (Unreal, Blender, Mixamo)

**Send to** on an asset's page imports it into an Unreal project, opens it in Blender, or starts the loop with Mixamo, AccuRIG or
Cascadeur. See [connected-tools.md](connected-tools.md).

## Agents (MCP)

Registered globally for Claude Code (user scope, in `~/.claude.json`). To register on another machine:

```powershell
claude mcp add --scope user asset-forge -- "path\to\Asset Forge\.venv\Scripts\forge.exe" mcp
```

Tools: `list_projects`, `create_project`, `get_project`, `update_project`, `add_reference`,
`list_pipelines`, `run_pipeline`, `list_assets`, `get_asset`, `import_file`, `tag_asset`, `export_asset`,
`list_folders`, `organize_assets`, `list_jobs`, `retry_job`, `list_souls`, `soul_search`, `attach_soul`,
`list_refiners`, `refine_start`, `refine_review`, `refine_status`, `refine_list`, `refine_cancel`,
`pixel_config`, `pixel_validate`, `engine_status`, `send_to_engine`, `open_in_blender`, `rig_hand_off`,
`character_build`, `modeling_guide`, `run_batch`, `job_status`, `cancel_job`.

**Long jobs**: `run_pipeline` with `wait=0` answers at once with a `job_id`, and a call that reaches its time limit leaves the job
running and gives the same id. `job_status` waits for it, `cancel_job` stops it and `run_batch` queues several runs. Jobs started
by an agent end when its session closes.
`run_pipeline` and `get_asset` return a thumbnail of the image.

## Desktop shortcut

`powershell -ExecutionPolicy Bypass -File scripts/install-shortcut.ps1` creates the **Asset Forge** shortcut (icon in
`branding/icon.ico`, generated by the app itself). It starts `forge up` in the background when needed and opens the UI in an app
window (Edge `--app`). Logs in `.logs/forge-up*.log`.

## Web UI

`uv run forge serve` and open http://127.0.0.1:8765. To develop the UI with hot reload:
`npm run dev --prefix web` (port 5173, proxying to the API).

- **Assets**: gallery with search and modality filter; drag files to import.
- **Generate** (`/generate`): any pipeline, with a form generated from the parameter schema.
- **Style**: global style, system prompt, palette, references and per-modality blocks.
- **Asset detail**: viewer, version history, metadata and tags, "use as input".
  In 2D, the **Edit** tab has pencil, eraser, eyedropper, flip/rotate and a mask with an
  instruction to edit a region with AI.

## 3D

The `3d.*` pipelines (generation with Hunyuan3D 2.1 or TRELLIS.2, editing, lowpoly, repair, UV and textures, rig and animation, 3D printing and part splitting) are documented in [`packages/forge_3d/README.md`](../packages/forge_3d/README.md). The dedicated ComfyUIs are installed by `comfy/` (see [`comfy/README.md`](../comfy/README.md)).

### Modeling by script (Sculta)

`3d.script` models hard-surface objects (props, furniture, architecture, mechanical parts) as exact, closed solids with
materials. It runs on [Sculta](https://github.com/wrong-nebula/sculta) (MIT), a modeling engine for AI written in Rust, and needs
neither Blender nor a graphics card. Install it in **Setup › Tools and accounts** (about 7 MB): Asset Forge downloads one
fixed version from the project's GitHub release and checks its hash before using it.

- **With a description** (`prompt`): the AI chosen for the project chat in Options (Claude or a local model) writes the script,
  corrects the errors the engine reports, looks at the preview and improves the model (`review` rounds).
- **With a script** (`code`, or `code_file` for a long one): agents call `modeling_guide` (MCP) to learn the language and send the script themselves.
- **To change a model**, use it as the input with a new description or script: the result is a new version. The script is
  kept in the asset as `model.sculta`.
- **Models of the project** can be placed in the script with `asset("slug")`: move, turn, scale and repeat them with `inst(...)`.
  Generated models are not clean solids, so they can't be cut or joined there; use `3d.cut` for that.
- Scripts run without access to files and with a time limit.
- Not for characters and other organic shapes: use `3d.image_to_3d`. Sculta does not rig or animate.

`FORGE_SCULTA`, or `3d.sculta_path` in `settings.json`, points to another copy of the program.

### Fixing a generated model

| Problem | Pipeline |
|---|---|
| A lump or backpack the AI invented | `3d.flatten`: a box around it and the side it sticks out to |
| A piece must move by itself (magazine, wheel, lid) | `3d.cut`: a plane or a box; both sides are closed and the piece gets its own pivot |
| One color is wrong | `3d.recolor` (model) or `2d.recolor` (image); `preview_only` shows the affected area in pink |
| The texture tears after a strong reduction | `3d.simplify` with `bake: true` |
| Something in the character's hands became part of the model | generate again with `remove: ["the rifle in the hands"]` |
| The back was guessed | `side_views` with straight back and side pictures (`2d.view` draws them) |

The preview of every model shows the axes and the size in meters, which is what these parameters use. Extra views help, but do not
guarantee every detail: look at the back and the sides before going on. When you describe an object with repeated parts, say
where each one is ("two wheels at the front, one at the back"), not only how many there are.

### Sending models to Unreal

- **One model**: export with `3d.fbx` and `purpose: unreal_static`: a Static Mesh in centimeters, with `front`, `pivot` and
  `sockets` (muzzle, grip...). Textures are saved next to the FBX, named by their content: import the whole folder and the material
  comes with them already linked. Base color and normal are linked; metal and roughness are not carried by the FBX.
- **A scene of repeated pieces** (`3d.script` with instances): export with `3d.unreal_kit`: one FBX for each different piece,
  `layout.json` and `import_in_unreal.py`, which imports the pieces and puts every copy in its place.

### Meshy and Tripo (your own account)

3D generation runs on your computer. If you have an account at [Meshy](https://www.meshy.ai) or
[Tripo](https://www.tripo3d.ai), paste its API key in **Options › Cloud 3D** and these pipelines become usable too:

| Pipeline | What it does |
|---|---|
| `3d.cloud_text_to_3d` | text → textured 3D model |
| `3d.cloud_image_to_3d` | one to four images → textured 3D model |
| `3d.cloud_texture` | new texture for a model, from a text or an image |
| `3d.cloud_remesh` | cleaner topology with fewer triangles |
| `3d.cloud_rig` | skeleton and ready-made animations, saved as an editable animation asset |

- **They cost credits of your account.** The form shows the estimated price and your balance. Meshy's API needs a paid
  plan; Tripo is pay as you go. Check each service's terms: models made on free accounts have limits on commercial use.
- **What leaves the computer:** the prompt, the images or the model of that job, and nothing else. Images are re-encoded
  without metadata. Projects marked 18+ are never sent.
- **The key** is stored in `settings.json`, next to the projects folder, or read from `MESHY_API_KEY` / `TRIPO_API_KEY`.
- **Nothing is paid twice.** A request that times out is not repeated. The job log has the task id: run the pipeline
  again with it in `resume_task` to download a finished result for free (Meshy keeps files for 3 days, Tripo for 7).
- **Cancelling** returns the credits only while Meshy has not started the task. Tripo has no way to cancel.

Code: clients in `forge_core/cloud3d.py`, pipelines in `forge_3d/cloud_pipelines.py`.

## Extending

A modality is a Python package that exposes `Modality` in the `forge.modalities` entry point
(see the top of `forge_core/pipeline.py`) and, optionally, `web/src/modalities/<name>/index.tsx`
calling `registerModality({viewers, panels, thumbnail, routes})` (see `web/src/core/registry.ts`).

## Tests

```powershell
uv run pytest packages
npx --prefix web tsc -b
npm test --prefix web            # vitest: sprite document and .aseprite in the browser
```

## License

The **code** in this repository is under the [MIT license](../LICENSE): personal and commercial use, modification and
redistribution are free, as long as the copyright notice is kept.

### Notice about AI models and third-party tools

The MIT license applies **only to Asset Forge's code**. Asset Forge does not include or redistribute model weights:
`forge` (the Setup screen, `download_models.py`) downloads each model from its original source, and each one comes with **its
own license**, which applies to the model and, in many cases, to what you generate with it. Some of those licenses:

- forbid or limit **commercial use** (or require a paid license above a revenue or user count);
- **exclude territories** (for example, the Tencent Hunyuan Community License, for Hunyuan3D, does not apply in the European
  Union, the United Kingdom and South Korea);
- are **gated** (you must accept the terms on Hugging Face before downloading, like TRELLIS.2's DINOv3);
- carry **acceptable use rules** (OpenRAIL licenses, like SDXL's).

| Feature | Models used |
|---|---|
| 2D images and editing | Z-Image Turbo, Qwen-Image 2.1, Qwen-Image-Edit 2511, SDXL base 1.0 |
| 3D | Hunyuan3D 2.0 MV / 2.1 (shape and PBR texture), TRELLIS.2 + DINOv3 |
| Video and animation | Wan 2.2 (TI2V 5B, I2V 14B) and acceleration LoRAs |
| Audio | Stable Audio 3, ACE-Step 1.5 |
| Upscale and background removal | BiRefNet and upscale models |
| LLMs | local models through Ollama (e.g. Qwen3) and, optionally, the Claude API (Anthropic's terms) |
| Engine | ComfyUI (GPL-3.0) and third-party custom nodes (their own licenses), running as separate processes |
| 3D animations | Universal Animation Library (Quaternius, CC0), which you download separately |

**Before using a generated asset commercially, read the current license of the model that generated it** on its
official page (model card on Hugging Face or the author's site). Licenses change between versions, and this list is only a
starting point, not legal advice. Asset Forge and its authors give no warranty about
rights in the models or the generated assets; responsibility for the use lies with whoever generates.
