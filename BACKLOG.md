# Backlog

Requests registered for later (order = suggested priority).

## In progress
- [ ] **Audio** (`forge_audio`): SFX (Stable Audio 3), music (ACE-Step 1.5), retro sounds (sfxr, CPU),
      editing/effects/loops, layered mixing, WAV/OGG/MP3 export, player with waveform in the UI.
- [ ] **VFX** (`forge_vfx`): portable shaders (GLSL → Godot / Unity / HLSL-XNA / Shadertoy) with a live editor,
      particle systems with preview, bake to flipbook/sprite sheet/GIF, Godot/Unity export.

## Publishing on GitHub (public repository)
- [ ] **English documentation**: main README in English (keep the Portuguese one as `README.pt-BR.md`),
      installation guide, MCP guide for agents, pipeline reference (generated from `list_pipelines`).
- [ ] **Support for installing on other machines**
  - remove hard-coded paths of this machine (junctions, local `.python`, fixed port);
  - installer/bootstrap (`install.ps1` / `install.sh`): uv, Node (or a prebuilt web in the release), `uv sync`,
    GPU/CUDA and ComfyUI detection (existing Desktop or a dedicated portable install);
  - file-based config (`~/.asset-forge/config.toml`) instead of environment variables only;
  - ~~License~~ (MIT, done), CONTRIBUTING, CI (pytest + web build) and a release with the web already built.
- [ ] **Settings and Downloads page (Modly style)**
  - dependency status (ComfyUI and each instance, torch/CUDA, Node, disk space);
  - model catalog per feature (2D, animation, 3D, audio…) with size, origin, license and
    "required for", download/remove button, progress and resume, Hugging Face token;
  - unavailable pipelines appear disabled with what is missing to install;
  - folders (projects, models), port, Claude API key for the automatic critic.

## Desktop
- [ ] **Desktop "port" of the web app (like Modly)**: no heavy Electron, but a light native window
      (e.g. pywebview/Tauri or Edge `--app`) that starts `forge up` in the background, a tray icon
      (open / reload / quit, shutting down ComfyUI and the server), and an installer with shortcuts.
      The intermediate step already exists: `scripts/launch.ps1` + `scripts/install-shortcut.ps1`
      (an "Asset Forge" desktop shortcut, icon in `branding/icon.ico`).
