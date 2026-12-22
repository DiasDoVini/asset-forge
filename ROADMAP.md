# Launch ROADMAP: Asset Forge

<!-- pm:kanban-note -->
> **Tracking:** the progress of each item in this roadmap lives on the maintainer's kanban board. This file is the strategy; the board is the state.

> This file is about **launching and maintaining** Asset Forge as open source. Feature requests stay in [BACKLOG.md](BACKLOG.md).

## Current state

- **What it is:** a **local** game asset generator on top of ComfyUI: 2D (text/image → 2D, editing, pixel art, sprite animation, slicing, atlas, textures and normal maps), 3D (Hunyuan3D 2.1 and TRELLIS.2, editing, UV, PBR texture, rig and animatable character), audio (SFX, music, sfxr, editing), VFX (portable GLSL shaders and particles, exported to Godot, Unity and XNA) and video (Wan 2.2). Plus the deterministic Pixel Studio, Creator Souls (image-RAG style), an Aseprite-level sprite editor and advanced generation (Claude reviews and asks for adjustments). Three interfaces on the same core: **CLI**, **MCP** and **web UI**.
- **Phase:** **functional alpha**. Rich in features, but so far only used on the maintainer's machine. The last work was preparing the public repository.
- **Ready to launch:** about **45%**. The features exist and have tests, but installing on another machine, English docs, CI, a release, local API protection and model license flagging are still missing.
- **Code:** a uv monorepo with 7 Python packages (`forge_core`, `forge_2d`, `forge_3d`, `forge_audio`, `forge_vfx`, `forge_video`, `forge_pixel`), about 43k lines. The web app (React 19 + Vite + shadcn/ui + three.js) has about 27k lines.
- **Tests:** about 390 pytest tests and 54 vitest tests (sprite document and `.aseprite`). There is no CI.
- **Repository:** `github.com/DiasDoVini/asset-forge`, **public**, MIT, branch `main`. No description, topics, releases or stars yet. No secrets or machine-specific paths in the tracked files.
- **Reference machine:** NVIDIA RTX 50-series with 16 GB of VRAM, CUDA 13 (cu130).

## History

| Date | Milestone |
|---|---|
| 30/09/2026 | Core (projects with style, versioned assets, subprocess job queue), 2D, 3D, web UI, user-scope MCP, sprite animation and persistent job history. |
| 01/10/2026 | Advanced 3D: Hunyuan3D-Paint 2.1, TRELLIS.2 in its own instance (:8190), skeletons with weights. Folders and categories. Advanced generation (generate → Claude reviews → adjust). Python inside the repo (`.python`) because of the Claude app's virtualized AppData. |
| 02/10/2026 | `forge up`: one command supervises the three ComfyUI instances and the server. |
| 06/10/2026 | `forge_audio` and `forge_vfx`, icon, desktop shortcut and BACKLOG. |
| 08/10/2026 | `forge_video` (Wan 2.2), per-project 18+ mode with a minors filter and local visual check, local LLM (Ollama), checkpoints and LoRAs. |
| 13/10/2026 | Creator Souls. Pixel Studio with validators. |
| 15/10/2026 | Importers (.aseprite, .pxo, PSD, KRA, sheets) and the sprite editor in 6 phases (layers, tools, selection, palettes, tilemaps, effects). |
| 20/10/2026 | Options screen (ComfyUI instance control) and Setup screen (model catalog, resumable downloads, winget). |
| 21/10/2026 | Qwen-Image 2.1, Workflows menu, job AI Assistant, project chat, textures/normal map/atlas and animatable 3D character. Last feature cycle. |
| 14/11/2026 | MIT license, removal of personal data, model license notice, dependencies with CVEs updated. History reset into a single commit pushed to the public repository. |

## To launch (prioritized checklist)

### P0: maintainer decisions
- [ ] **Name (maintainer decision).** "Asset Forge" is also the name of **Kenney**'s asset creation tool (sold on itch.io and Steam), well known in exactly this audience. Keeping the name causes confusion on itch.io and r/gamedev and brings trademark risk. Decide before any promotion. The `asset-forge` package is free on PyPI.
- [ ] **Scope of 0.1 (maintainer decision):** which modalities ship as stable and which as "experimental". Suggestion: 2D, pixel art, sprites, audio and VFX stable; 3D with Hunyuan3D stable; TRELLIS.2, 3D character, 14B video and Souls with LoRA experimental.
- [ ] **18+ mode (maintainer decision):** in a public repository it is a reputation risk and a risk of posts being removed. Options: off and hidden by default (recommended), or a separate plugin.

### P1: security and licenses (block the announcement)
- [ ] **Protect the local API.** The server listens only on `127.0.0.1` (good) and CORS only accepts Vite, but **there is no authentication or `Origin`/`Host` check**. Any page open in the browser can send a "simple" POST (no preflight) to:
  - `POST /api/setup/items/{id}/install`, which runs `winget` and PowerShell scripts;
  - stop or restart instances, delete jobs and Ollama models;
  - import files by multipart.
  With DNS rebinding, the page can also read the responses. Fix: middleware that rejects any `Host` other than `127.0.0.1`/`localhost` and any `Origin` from another site, plus a per-session token (own header) on state-changing methods. Tests for it. The MCP server is stdio and does not have this problem.
- [ ] Review the file server (`/files/...`) and uploads against path traversal, and document `FORGE_HOST` as "trusted network only".
- [ ] **`MODELS.md` and license in the Setup screen** (see "Model licenses"). Each catalog item shows license, commercial use and a link. Add a **"commercially safe mode"** that hides blocked models and uses Apache/MIT defaults (Z-Image for text→2D, SeedVR2 for upscale).
- [ ] `NOTICE` files and required attributions: "Built with DINOv3", "Powered by Stability AI", Gemma, Hunyuan.
- [ ] Souls: make clear that Souls and LoRAs built from third-party commercial game sprites are **never** distributed. For the demo, create a Soul from a CC0 collection (Kenney, Quaternius, OpenGameArt CC0).

### P2: installing on another machine
- [ ] **Documented requirements:** Windows 10/11, NVIDIA with **16 GB of VRAM** (tested on an RTX 50-series card; Qwen-Image-Edit fp8 is 20 GB and runs with offload), 32 to 64 GB of RAM, a driver with CUDA 12.8+. Disk: about **56 GB** for the essentials (Z-Image, Qwen-Image-Edit, upscale/background), about **195 GB** of models with everything, plus about 25 GB for the ComfyUI instances and 15 to 20 GB of LLMs in Ollama.
- [ ] **Installer** `install.ps1` (BACKLOG item): installs uv, ffmpeg and Git via winget, runs `uv sync`, downloads the **prebuilt web from the release** (no Node needed), detects the GPU, CUDA and Comfy Desktop, and opens the Setup screen on "Set up the essentials".
- [ ] File-based configuration (`~/.asset-forge/config.toml`) in addition to the `FORGE_*` variables. Make the in-repo `.python` optional; it is a workaround for the Claude app.
- [ ] **Test on a clean machine** (a VM with a GPU, or someone else's PC): from the README to the first generated image, noting every stumble.
- [ ] Linux: after 0.1. The instance scripts are PowerShell, installation uses winget, and the TRELLIS.2 wheels are Windows-only. **macOS is out** (no CUDA; most pipelines do not run).

### P3: docs, CI and release
- [ ] A short **English README** (what it is, GIF, requirements, installation, MCP in 3 lines, license table). The current README becomes `README.pt-BR.md`, and per-modality detail goes to `docs/`.
- [ ] **CI on GitHub Actions** (Windows and Ubuntu): `uv run pytest` for the tests without GPU, `tsc -b`, `vitest` and `npm run build`. Badge in the README.
- [ ] `CONTRIBUTING.md` (uv, tests, how to create a modality), `SECURITY.md`, issue templates (GPU, VRAM, ComfyUI version, job log) and `CHANGELOG.md`.
- [ ] Description, topics (`comfyui`, `mcp`, `mcp-server`, `gamedev`, `pixel-art`, `game-assets`, `stable-diffusion`, `local-ai`) and social preview on GitHub.
- [ ] **Release v0.1.0** with the built web zip and notes (requirements, licenses, what is experimental).
- [ ] **Demo:** a 60 to 90 s video (Claude Code creates a project via MCP, generates a sprite, animates it, exports to Godot, shows a 3D model and an SFX) and 3 or 4 GIFs in the README, with original or CC0 assets.

### P4: distribution
- [ ] **PyPI:** `forge-core` already belongs to another project. Rename the packages (`asset-forge-core`, …) or publish everything as the single package `asset-forge`. Publish with trusted publishing on GitHub Actions. Goal: `uvx asset-forge mcp`.
- [ ] **MCP directories:** the official registry (`mcp-publisher`, namespace `io.github.diasdovini/*`, after PyPI, with the `mcp-name:` line in the README), Smithery, Glama, PulseMCP and the PR to `punkpeye/awesome-mcp-servers` (requires the Glama link).
- [ ] Posts (see "Channels").

## Model licenses

Checked on the official pages on 03/12/2026. Asset Forge's code is MIT and **does not redistribute weights**: each model is downloaded from its source. But the restrictions apply to whoever uses them and, in several cases, to what is generated.

| Feature | Model | License | Commercial use | Notes |
|---|---|---|---|---|
| Text → 2D (default) | Z-Image Turbo + Qwen3 4B + FLUX.1 VAE | Apache-2.0 | Yes | The VAE comes from FLUX.1-schnell (Apache, download requires registration on HF). |
| Text → 2D (optional) | **Qwen-Image 2.1 / 2.1 Turbo** + Qwen3-VL 8B | **Qwen Research License** (encoder: Apache) | **No**: research and evaluation only | Commercial use requires a separate license from Alibaba. Today the UI calls it "new" without a warning. **Mark as non-commercial.** |
| Edit, frames, views | Qwen-Image-Edit 2511 + Qwen2.5-VL 7B + Lightning LoRA | Apache-2.0 | Yes | |
| Upscale | **4x-UltraSharp** | **CC BY-NC-SA 4.0** | **No** | It is in the "essential" upscale item. Replace the default with SeedVR2 and make UltraSharp optional and flagged. |
| Faithful upscale | SeedVR2 3B | Apache-2.0 | Yes | |
| Background removal | BiRefNet | MIT | Yes | |
| Video and animation | Wan 2.2 TI2V 5B / I2V 14B, lightx2v LoRAs, umt5-xxl | Apache-2.0 | Yes | Responsible-use clause. |
| SFX | **Stable Audio 3** (small SFX, medium) + t5gemma | Stability AI Community License; Gemma Terms | **Yes, if annual revenue is under US$ 1M**, with registration at Stability | Download requires registration on HF, "Powered by Stability AI" attribution, training other models on the outputs is prohibited. Gemma: pass on the prohibited use policy. |
| Music | ACE-Step 1.5 | MIT | Yes | The model card says the generated music can be used commercially. |
| 3D | **Hunyuan3D 2.1 / 2.0 MV / Paint 2.1** | Tencent Hunyuan 3D Community License | Yes, with limits | **Does not apply in the EU, the UK or South Korea** (nor the outputs); above 1M MAU it requires a license from Tencent; AUP; NOTICE. |
| 3D | TRELLIS.2-4B | MIT | Yes | Dependencies (nvdiffrast etc.) have their own licenses, not checked. |
| 3D | **DINOv3** ViT-L/16 | DINOv3 License (Meta) | Yes | Download requires registration on HF; "Built with DINOv3" attribution; military, ITAR, nuclear use and use by sanctioned parties are prohibited. |
| Souls with LoRA, `2d.checkpoint` | SDXL base 1.0 | CreativeML Open RAIL++-M | Yes | The use restrictions (Attachment A) pass on to the user. Checkpoints and LoRAs brought by the user: their responsibility. |
| Engine | ComfyUI | GPL-3.0 | n/a | Runs as a separate process, no problem for MIT. The 3D instance uses the `jethac/ComfyUI` fork (PR #15020). |
| TRELLIS node | visualbruno/ComfyUI-Trellis2 | MIT | n/a | The o_voxel, CuMesh and FlexGEMM forks do not declare a license. |
| Local LLMs | Qwen3 / Qwen3.8 (Ollama), gemma4 (18+ check) | Apache-2.0 (Qwen3); Gemma Terms | Yes | Check the license of Qwen3.8 and the "abliterated" ones before recommending them in the catalog. |
| 3D animations | Universal Animation Library (Quaternius) | CC0 | Yes | Downloaded separately by the user. |
| Critic and chat | Claude API | Anthropic terms | Yes | Optional. |

**Summary:** the default path (Z-Image, Qwen-Image-Edit, BiRefNet, SeedVR2, Wan, ACE-Step, TRELLIS) is commercially clean. The points to flag in the UI are **Qwen-Image 2.1** (research), **4x-UltraSharp** (NC), **Hunyuan3D** (territory and MAU) and **Stable Audio 3** (revenue cap). None of this prevents releasing the code, but the Setup screen has to warn before the download.

## Launch channels

Suggested order, after P0 to P3:

1. **GitHub Releases:** the main channel (zip with the built web and the installer).
2. **MCP directories** (official registry, Smithery, Glama, PulseMCP, awesome-mcp-servers): Asset Forge's differentiator is being **agent-controlled**, and this is where people using Claude Code, Cursor and the like look for tools.
3. **Reddit**, one post per community with a short video and a different focus:
   - r/StableDiffusion and r/comfyui: pipelines and models;
   - r/gamedev, r/IndieDev and r/aigamedev: workflow and engine export;
   - r/godot: SpriteFrames and shaders.
   Read each one's self-promotion rules. On r/gamedev, AI content tends to get a negative reaction: show the editor and the non-AI tools (Pixel Studio, sprite editor, sfxr, atlas) alongside.
4. **PyPI:** `uvx asset-forge mcp`; a prerequisite for the official registry.
5. **Show HN:** when the installer is stable. A plain title ("local, MCP-driven game asset generator on ComfyUI").
6. **itch.io**, as a free tool (Tools category), with GIFs, requirements and the GitHub link. **Depends on the name decision** (Kenney's Asset Forge is there).
7. **Product Hunt:** last; the audience with a local GPU is small there.
8. **ComfyUI Registry:** not now. The project's own nodes (`forge_nodes`, `asset_forge_workflows`) are helpers. Only worth it if a node gains use outside Asset Forge.

## Languages

- **English** as the language of the code, docs and UI: the ComfyUI, MCP and gamedev communities are English-speaking.
- **pt-BR** as a complete translation (README.pt-BR.md and UI), since the author and the original content are Brazilian.
- Spanish and Simplified Chinese only if there is traction. The audience for the Qwen and Wan models is strong in China, but translating only the UI (without docs) pays off little.

## English refactor

Done: the code, docs and UI are in English, with a complete pt-BR translation.

## Maintenance after launch

- **Models and licenses (monthly):** check for license changes and broken Hugging Face links (Comfy-Org reorganizes repositories), and update `MODELS.md` and the catalog (`setup_catalog.py`, `comfy/models.json`).
- **ComfyUI:** follow the releases. Move the 3D instance from the `jethac/ComfyUI` fork back to an official tag when PR #15020 ships. Revalidate the TRELLIS.2 wheels with every new torch/CUDA.
- **Dependencies:** Dependabot or Renovate for Python (uv.lock) and npm; the 14/11 commit already fixed CVEs, and that needs to be routine.
- **Issues:** weekly triage with labels per modality and for "installation"/"GPU". Ask for the job log in the issue template (the Jobs screen already keeps it).
- **Releases:** every 4 to 6 weeks, with a CHANGELOG. Semantic versioning; 1.0 when installation on a clean machine is stable on Windows and Linux.
- **Security:** `SECURITY.md` with a contact; every new state-changing endpoint goes through the token middleware.
- **Downstream projects:** other projects use `forge.exe mcp`. Before breaking changes to the MCP tools, version them and announce it in those projects' roadmaps.
