# Market research: what Asset Forge is missing (Oct 2026)

Competitors evaluated:
- **2D:** Scenario, Layer, Leonardo, PixelLab, Retro Diffusion and Ludo.
- **3D:** Meshy, Tripo, Rodin, Sloyd, CSM and Kaedim.
- **Audio:** ElevenLabs SFX v2.
- **Engines:** Unity AI and Roblox Cube.

## What Asset Forge already has

Trained style (Souls + LoRA), animated sprites, autotile tilesets, image/text → 3D, 3D segmentation, agent control
via MCP, sheet + JSON (Aseprite/TexturePacker), character directions and part-based rig.

## Gaps, from most to least valuable

| # | Gap | Who has it | Feasible locally with |
|---|---|---|---|
| 1 | Seamless texture + PBR set (height, normal, AO, roughness) from 2D | Scenario, Layer, Leonardo, Unity AI | numpy/scipy + Qwen-Edit (already installed) |
| 2 | Normal map for 2D sprites (Godot/Unity 2D lighting) | Laigter, SpriteIlluminator (no AI) | numpy/scipy |
| 3 | Atlas with several assets + engine presets (Godot `.tres`, Unity, Phaser) | Layer/Scenario (plugins), Ludo | Pure Python |
| 4 | Batch palette and color variations | Layer, Scenario | numpy |
| 5 | Consistent character sheet (turnaround) | Scenario, Layer, PixelLab | Qwen-Image-Edit 2511 (already installed) |
| 6 | Seamless audio loop (OGG with LOOPSTART) | ElevenLabs SFX v2 | numpy/scipy |
| 7 | LOD chain + collision mesh | Sloyd, Rodin | trimesh (already used) |
| 8 | Sprite → Spine parts | Layer | OCS (large download) |

Further ahead: automatic humanoid rig with retargeting (UniRig / Make-It-Animatable).

## Implemented in this round

Gaps 1, 2 and 3 (see the README: `2d.seamless`, `2d.material`, `2d.normalmap` and the atlas exporter).

Sources:
- [Scenario textures](https://scenario.com/features/textures)
- [Layer Tileable Texture](https://layer.ai/tools/layer--tileable-texture.md)
- [Godot 2D lights](https://docs.godotengine.org/en/stable/tutorials/2d/2d_lights_and_shadows.html)
- [Aseprite Wizard (Godot)](https://godotengine.org/asset-library/asset/edit/21233)
- [PixelLab](https://pixellab.ai/)
- [ElevenLabs SFX v2](https://the-decoder.com/elevenlabs-releases-version-2-of-its-ai-sound-effects-model-with-longer-clips-and-better-audio-quality/)
- [Sloyd](https://sloyd.ai)
- [Layer Spine Components](https://layer.ai/tools/layer--create-spine-components)
- [UniRig](https://github.com/VAST-AI-Research/UniRig)
