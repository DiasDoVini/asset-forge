# Model research, December 2026

What is new in open models for the features Asset Forge has, and what to do about it. Checked on 2026-12-27 from model
cards, repositories and changelogs. **Nothing here was run on our side**, unless it says so. Sizes are the files needed.
License notes are a reading of the texts, not legal advice.

## Done in this round

- **License of each model in Setup**, with a badge: commercial use OK, with conditions, or not allowed.
- **Qwen-Image 2.1 (Turbo and full) is non-commercial** (Qwen Research license). It was already optional; the engine's
  description, the job log and the asset's metadata (`license_use`) now say it. Z-Image Turbo (Apache-2.0) stays the default.
- **4x-UltraSharp is non-commercial** (CC BY-NC-SA 4.0) and was the automatic upscale. `2d.enhance` in `auto` now uses
  SeedVR2 (Apache-2.0), which is slower and more faithful. `method=esrgan` still picks UltraSharp.
- **Lucida** (MIT, 0.88 GB) as an optional second background remover: `2d.remove_bg` with `model=lucida`. In its authors'
  test it beats BiRefNet on drawings, effects and glass, and loses on hair and thin parts.
- **Gemma 4 12B** (Apache-2.0, 7.7 GB) in the local LLM list: reads images and fits in 16 GB of VRAM.

## Next: needs a newer ComfyUI

The 2D templates below need ComfyUI 0.49 or later. The installers pin 0.34 plus a pull request (Hunyuan3D instance) and
0.38.1 (TRELLIS.2 instance). Update a **copy** first and check that the custom nodes still load.

| Model | What it brings | License | Download |
|---|---|---|---|
| Seamless Tiling nodes | seamless textures from any image model, no extra weights | GPL-3.0 (ComfyUI) | none |
| [Comfy Tatami](https://huggingface.co/Comfy-Org/Comfy-Tatami) | one texture → base color, normal, height, roughness, AO; use image-to-material only | Apache-2.0 | ~29.8 GB |
| [Pixal3D multi-view](https://huggingface.co/Comfy-Org/Pixal3D) | up to four views → PBR mesh; candidate to replace Hunyuan3D 2.0 MV | MIT (the card has a flag for the EU) | 5.6 GB + ~3.3 GB of encoders |
| [TRELLIS.2 in the ComfyUI core](https://huggingface.co/Comfy-Org/TRELLIS.2) | the same model without the custom node | MIT + DINOv3 | 5.3 GB + ~3.3 GB of encoders |

## Worth testing

| Area | Model | Why | License | Download |
|---|---|---|---|---|
| Image | [MOSS-Image SFT](https://huggingface.co/Comfy-Org/MOSS-Image) | follows prompts better than Z-Image in one test; layout and depth control (ComfyUI 0.42+) | Apache-2.0 | ~13 GB |
| Image | Z-Image Turbo [int8 / nvfp4](https://huggingface.co/Comfy-Org/Z-Image-Turbo) | same model in 6.2 / 4.5 GB instead of 12.3 | Apache-2.0 | 4.5–6.2 GB |
| Layers | Ming-Image-0.2-Design-Layer | splits a character into transparent parts for 2D rigging; new and little tested | MIT | ~15 GB |
| Upscale | SeedVR2 7B sharp int8 | higher quality tier of the current upscaler | Apache-2.0 | 8.3 GB |
| Video | LTX-2.5 + Alpha-Gen | sound, first/last frame, transparent effects; wants 64 GB of RAM | free under a revenue limit, gated | ~38 GB |
| Video | Wan2.2-Animate-2 distill | copies the motion of a reference video | Apache-2.0 | ~18 GB |
| Mesh | Direct3D-V3 1.1 | adds detail to a coarse mesh; peaks near 16 GB of VRAM | MIT + DINOv3 | ~6.5 GB |
| Rig | [SkinTokens](https://github.com/Aero-Ex/ComfyUI-SkinTokens) | skeleton for any shape, not only humanoids | MIT | ~1.1 GB |
| Motion | Kimodo-SOMA-RP-v1.2 | text → humanoid motion, up to 10 s | NVIDIA Open Model | ~2.4 GB |
| Retopology | LATO.2 | low-poly triangles; no better than decimation in one independent test | MIT | 3.6 GB |
| Music | ACE-Step 1.5 XL turbo | bigger version of the current model | MIT | ~20 GB |
| Effects | MOSS-SoundEffect v2 | 48 kHz sound effects without a revenue limit | Apache-2.0 | 11.2 GB |
| Voices | Qwen3-TTS, VoxCPM2 | NPC lines, a feature we do not have; both list Portuguese | Apache-2.0 | 4.5–5 GB |

Test order: SkinTokens on five creatures; Pixal3D against TRELLIS.2 and Hunyuan3D on the same five images; Tatami on the
map materials; MOSS-Image against Z-Image.

## Keep

Z-Image Turbo, Qwen-Image-Edit 2511, BiRefNet, SeedVR2, Wan 2.2, TRELLIS.2, Stable Audio 3 small, ACE-Step 1.5, Qwen3.8 27B
and the procedural humanoid rig. No open release found that is clearly better for the same use, license and 16 GB of VRAM.
Wan 2.5 and later, and Hunyuan3D 2.5 and later, have no open weights.

## Avoid

- **MiniMax H3 and H3-Image:** the license bars using the outputs in the EU, the UK, South Korea and the USA.
- **RMBG-3.0, Fibo 2.0, Sint Albedo, UniMate, MMAudio, OmniVoice, Breeze TTS 2:** non-commercial.
- **UltraTex 9B:** built on a non-commercial base.
- **SAM 3D Objects, HY-World 2.0, SQuadGen:** need Linux or much more VRAM.

## Paid services

Meshy and Tripo are available through the user's own key; see [Meshy and Tripo](guide.md#meshy-and-tripo-your-own-account).
