# Parity with Aseprite and Pixelorama: research and plan

Research done on 15/10/2026. Reference versions:
- **Aseprite v1.3.x**: v1.3 came out in Nov/2023 and brought tilemap layers, skew and the stabilizer; the current branch is 1.3.18.
- **Pixelorama v1.2.3** (Sep/2026). v1.1 brought tilemap, audio layers, indexed mode and text; 1.1.1 brought isometric/hexagonal tiles; 1.2.x brought a gradient tool, .aseprite export, SVG and the Corner Pin effect.

Sources: [Aseprite docs](https://www.aseprite.org/docs/), [ink](https://www.aseprite.org/docs/ink/),
[dynamics](https://www.aseprite.org/docs/dynamics/), [sprite sheet](https://www.aseprite.org/docs/sprite-sheet/),
[v1.3 blog](https://blog.aseprite.org/2023/11/27/aseprite-v13/), [Pixelorama site](https://pixelorama.org/),
[Pixelorama tools](https://pixelorama.org/user_manual/tools/),
[Pixelorama releases](https://github.com/Orama-Interactive/Pixelorama/releases),
[Pixelorama v1.1 devlog](https://orama-interactive.itch.io/pixelorama/devlog/913933/pixelorama-v11-is-out).

## What Asset Forge already has

- **Pixel Studio** (`web/src/modalities/pixel`): a 1-layer, 1-frame editor with the palette locked by the spec. Tools: pencil, eraser, 4-connected bucket, eyedropper, line, rectangle, select/move, X mirror, undo/redo and automatic outline. It also has the L-side preview, the safe area and the pivot, the acceptance validators, and editing as text (pixel map).
- **2D editor** (`web/src/modalities/2d/ImageEditor.tsx`): pencil, eraser, eyedropper, flip/rotate and a mask for AI editing.
- **Animation**: the `animation` asset stores frames with duration and tags. There is a viewer, non-AI editing through the `2d.anim_edit` pipeline (delete, duplicate, move, fps, ping-pong, mirror) and export to GIF, sprite sheet + Aseprite/TexturePacker JSON, frames and `.aseprite`.
- **Formats**: imports and exports `.aseprite`, imports GIF/APNG, sprite sheets and ZIP, and has the sprite slice editor.
- **Differentiators neither of them has**: AI generation and editing, Souls, spec validators, pipelines and MCP.

## Comparison (✅ has · 🟡 partial · ❌ missing)

| Area | Aseprite | Pixelorama | Asset Forge today |
|---|---|---|---|
| Layers (visibility, lock, opacity, rename, order) | ✅ | ✅ | ❌ (1 layer) |
| Layer groups, blend modes | ✅ | ✅ (+ group blending) | 🟡 read-only from .aseprite |
| Clipping mask | ❌ | ✅ | ❌ |
| Timeline: frames × layers (cels), linked cels | ✅ | ✅ | 🟡 frames in the viewer only |
| Duration per frame, tags with direction/repeats | ✅ | ✅ | 🟡 data yes, editor no |
| Onion skin (before/after, colors, opacity) | ✅ | ✅ | ❌ |
| Drawing while the animation plays | ❌ | ✅ | ❌ |
| Pixel-perfect pencil, brush sizes/shapes, custom brush | ✅ | ✅ | 🟡 only 1 px square |
| Inks: simple, alpha, copy alpha+color, lock alpha, shading | ✅ | 🟡 (shading tool) | ❌ |
| Dynamics (pressure/speed), stabilizer | ✅ | 🟡 | ❌ |
| Horizontal/vertical/diagonal symmetry, movable axis | ✅ | ✅ | 🟡 only X at the center |
| Line, Bézier curve, rectangle, ellipse, polygon, contour | ✅ | ✅ (no contour) | 🟡 line and rectangle |
| Contiguous/global bucket, tolerance, gradient (dithering) | ✅ | ✅ (gradient in 1.2.2) | 🟡 contiguous bucket |
| Text (pixel fonts) | 🟡 (via script/ext.) | ✅ | ❌ |
| Selection: rectangle, ellipse, lasso, polygon, magic wand, by color, by drawing; add/subtract/intersect | ✅ | ✅ | 🟡 rectangle only |
| Transform: move, rotate, scale, skew with pixel art algorithms (RotSprite, cleanEdge, OmniScale) | ✅ (RotSprite) | ✅ | ❌ |
| Color mode RGB / Indexed / Grayscale | ✅ | ✅ (indexed in 1.1) | 🟡 locked palette |
| Palettes: edit, sort, ramps, load/save (.gpl, .pal, .ase, .png, .hex) | ✅ | ✅ | 🟡 project palette only |
| Adjustments: HSV, brightness/contrast, curves, replace color, invert, outline, shadow, gradient map, pixelize, posterize | ✅ | ✅ (non-destructive effects) | 🟡 auto outline |
| Non-destructive layer effects | ❌ | ✅ | ❌ |
| Tiled mode (mosaic preview) | ✅ | ✅ | ❌ |
| Tilemap layers and tilesets (rectangular; Pixelorama: iso/hex) | ✅ | ✅ | 🟡 autotile (pipeline) |
| Slices (9-slice, pivot) | ✅ | ❌ | 🟡 spec pivot/safe area |
| Pixel grid, custom grid, guides, rulers | ✅ | ✅ | 🟡 pixel grid |
| Reference image | ✅ | ✅ | ❌ |
| Preview in a separate window / minimap | ✅ | ✅ | 🟡 fixed previews |
| Canvas: resize sprite/canvas, crop, rotate/flip everything | ✅ | ✅ | 🟡 2D: rotate/flip |
| Import sprite sheet | ✅ | ✅ | ✅ (Slice) |
| Export sheet (+JSON), GIF, PNG seq., video | ✅ | ✅ (+ video, SVG) | ✅ (video through forge_video) |
| Native formats (.aseprite/.pxo), PSD/Krita | .aseprite | .pxo, reads .aseprite/.psd/.kra | ✅ .aseprite; ❌ layered .pxo/.psd |
| User data on elements | ✅ | ✅ | 🟡 asset `extra` |
| Audio layers / 3D layers | ❌ | ✅ | ❌ (audio is another modality) |
| Scripting (Lua), extensions | ✅ | ✅ (extensions) | 🟡 Python pipelines + MCP |
| Batch export CLI | ✅ | ✅ | ✅ (`forge export`) |
| Configurable shortcuts, panel layout | ✅ | ✅ | ❌ |

## Proposed architecture

Today there are **two** editors (Pixel Studio with a locked palette and the 2D ImageEditor). The proposal is a **single sprite document** in the front end: the `asset-forge-sprite/1` format, with layers, frames, cels, tags, slices, palette and color mode. It would be saved as `sprite.json` + cel PNGs (or directly as `.aseprite`, which we already know how to read and write).

On top of that document there would be a **full editor**, used by 2D, animation and pixel art assets. Pixel Studio would remain a "spec mode" of this editor, with a locked palette, validators and pivot.

On save, the server generates a new version (composition, `animation.json`, sheet, GIF), so the AI, the exporters and MCP keep working.

## Plan in phases

Each phase is deliverable and testable on its own.

1. ✅ **Document core + layers and frames** (done on 15/10/2026; **Sprite** tab and **New sprite** button).
   - Sprite model (layers, groups, opacity, visibility, lock, blend modes, linked cels), with command-based undo/redo.
   - Timeline (frames × layers, drag, duration, tags), onion skin and play/loop.
   - Save and open as an asset version and as a layered `.aseprite`, reusing the current reader/writer.
2. ✅ **Complete drawing tools** (done on 15/10/2026; left out: custom brush from the selection, which depends on Phase 3, and pen-pressure dynamics).
   - Pixel-perfect, brushes (size, square/round, brush from selection) and inks (simple, alpha, lock alpha, shading).
   - X/Y symmetry with a movable axis, curve, ellipse, polygon and contour.
   - Global bucket with tolerance, gradient with dithering, stabilizer and eyedropper with layer/composite.
3. ✅ **Selection and transformation** (done on 15/10/2026; left out: skew and the cleanEdge algorithm; RotSprite covers rotating and scaling).
   - Selections (lasso, polygon, magic wand, by color, by drawing) with add/subtract/intersect.
   - Copy/paste between frames, move/scale/rotate/skew with RotSprite or cleanEdge, flip and rotate the selection.
   - Resize the sprite and the canvas, and crop.
4. ✅ **Color and palettes** (done on 15/10/2026; left out: color curves and per-frame palette).
   - RGB/indexed/gray modes, palette editor (sort, ramps, replace color across the whole sprite).
   - Import and export `.gpl`, `.pal`, `.hex`, `.ase` and PNG.
   - Adjustments: HSV, brightness/contrast, invert, posterize, outline, shadow and gradient map.
5. ✅ **Game features** (done on 15/10/2026; left out: isometric/hexagonal tiles, flipping/rotating tiles and slices with different keys per frame).
   - Tiled mode, tilemap layers and tilesets (rectangular first; iso/hex later), integrating with Pixel Studio's autotile.
   - Slices with 9-slice and pivot, exported in the JSON.
   - Custom grid, guides, reference image, floating preview and text with pixel fonts.
6. ✅ **Pixelorama extras** (done on 15/10/2026; left out: 16-bit/CMYK PSD and non-RGBA-8-bit layered KRA, which come in flattened, and a configurable panel layout).
   - Non-destructive layer effects (outline with thickness, shadow, HSV, brightness/contrast, invert, gray, posterize, gradient map, replace color, fit to palette), ordered and toggleable; clipping mask. Both go into the `.aseprite` (layer user data) and the server composes the same as the editor (`forge_2d/effects.py`).
   - Drawing while the animation plays: the stroke stays on the frame where it started or, with **✎ every frame**, continues on every frame that passes.
   - Import `.pxo` (layers, groups, mask, frames, tags), PSD (layers, groups, unicode names, RLE) and KRA (layer tree, offset, modes, keyframes). Through the gallery the browser converts to `.aseprite` with layers; through the CLI/MCP the server imports `.pxo` flattened (animation) and KRA through `mergedimage.png`.
   - Configurable shortcuts (keyboard icon in the editor): several combinations per action, highlighted conflicts, restore defaults; saved in the browser.
   - 3D and audio layers are out: in Asset Forge, 3D and audio are already their own modalities.

Phase 1 is the base of all the others and the biggest architecture change. Phases 2 to 4 deliver most of what is used day to day.
