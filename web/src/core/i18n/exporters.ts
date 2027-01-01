// Exporter titles, descriptions and parameter help shown in the Export dialog. The server sends them in English
// (the Python `Exporter` classes); the English text here must match it. Unknown ids/texts fall back to the server's.
import type { ExporterInfo, JsonSchema } from '@/core/api'
import { tr } from '@/core/i18n'

const EXPORTERS: Record<string, { title: string; description?: string }> = {
  '2d.gif': { title: tr('Animated GIF') },
  '2d.sheet': { title: tr('Sprite sheet (grid)'), description: tr('All frames in one grid image, with a JSON of frames and durations.') },
  '2d.aseprite': { title: 'Aseprite (.aseprite)', description: tr('Aseprite file (RGBA, 1 layer) with durations and tags; images become a 1-frame file.') },
  '2d.frames': { title: tr('Separate frames (PNG)') },
  '2d.spriteset': { title: tr('Character sprite set'), description: tr('All animations of this sprite in a single sheet (one row per animation) with tags in the JSON.') },
  '2d.png': { title: tr('PNG (scale)') },
  '3d.mesh': { title: tr('3D mesh'), description: tr('Export the mesh as GLB, OBJ, STL, PLY or 3MF, converting units, scale, up axis and pivot.') },
  '3d.print_kit': { title: tr('Print kit'), description: tr('All printable files (model or split parts + dowel pin) and a README with counts and tolerances.') },
  '3d.animation_glb': { title: tr('Animated GLB'), description: tr('glTF binary with the part hierarchy and animation clips (Unity, Godot, Unreal, Blender, three.js).') },
  '3d.animation_media': { title: tr('GIF / video'), description: tr('Turns frames rendered by the web viewer (a sprite sheet) into a GIF, MP4 or WebM.') },
  '3d.fbx': { title: 'FBX', description: tr('FBX for Unreal Engine (static mesh with sockets), Mixamo, AccuRIG, Cascadeur and other tools. Converted by the installed Blender.') },
  '3d.unreal_kit': { title: tr('Unreal kit with placement'), description: tr('For scenes with repeated pieces (3d.script with instances): one FBX per different piece, in centimeters, a layout.json with the place of every copy and a script that imports them and builds the scene in Unreal. Converted by the installed Blender.') },
  'audio.file': { title: tr('Audio file'), description: tr('WAV / OGG / MP3 / FLAC with rate, channels and variations; optional loop metadata.') },
  'map.godot': { title: tr('Godot 4 scene'), description: tr('A .tscn with the terrain mesh, water, assets (glTF), placeholders and lights, plus a Terrain3D heightmap and splat maps. Copy the folder into the project.') },
  'map.unity': { title: tr('Unity terrain'), description: tr('RAW 16-bit heightmap, splat maps and terrain layers, with an editor script (Tools > Asset Forge) that builds the Terrain and places assets, placeholders and lights.') },
  'map.unreal': { title: tr('Unreal Engine 5 level'), description: tr('A package with one Python script that builds the finished level in the editor: painted Landscape, water, models, spawn points and triggers, light and navigation. On Unreal 5.9 or newer; older versions get the terrain as a mesh.') },
  'map.tiled': { title: tr('Tiled map (2D)'), description: tr('Top-down picture as an image layer plus object layers (objects, scatter, regions, paths) in .tmj.') },
  'map.topdown': { title: tr('Top-down picture'), description: tr('High-resolution top-down render, optionally with object names.') },
  'vfx.shader_code': { title: tr('Engine shader'), description: tr('Generates the shader code for Godot, Unity, XNA/tModLoader, GLSL/WebGL, Shadertoy or plain HLSL.') },
  'vfx.flipbook': { title: tr('Flipbook (sprite sheet / GIF / frames)'), description: tr('Renders the shader or particles into frames: sprite sheet with JSON (Aseprite), GIF and PNGs. Works in any engine (Terraria, GameMaker, Phaser...).') },
  'vfx.particles_engine': { title: tr('Engine particles'), description: tr('Godot 4 (.tscn with CPUParticles2D + textures) or Unity (JSON + textures + AssetForgeParticles.cs).') },
  'video.file': { title: tr('Video file'), description: tr('MP4 (H.264), WebM (VP9), GIF, PNG frames or sprite sheet, with time slicing, size and fps.') },
}

// Field(description=...) of the exporters' params, keyed by the English text.
const PARAMS: Record<string, string> = {
  'A named point where the game attaches something: muzzle, grip, magazine.':
    tr('A named point where the game attaches something: muzzle, grip, magazine.'),
  'point of the model in meters (X, Y up, Z front), as in its preview':
    tr('point of the model in meters (X, Y up, Z front), as in its preview'),
  'degrees around X, Y and Z':
    tr('degrees around X, Y and Z'),
  'animated: mesh, skeleton and every animation (Cascadeur, Unity, Maya); auto_rig: only the mesh in its rest pose, what Mixamo and AccuRIG ask for; unreal_static: one Static Mesh in centimeters with clean transforms. In Unreal, X is the model\'s X, Y is its front (Z) and Z is its height':
    tr('animated: mesh, skeleton and every animation (Cascadeur, Unity, Maya); auto_rig: only the mesh in its rest pose, what Mixamo and AccuRIG ask for; unreal_static: one Static Mesh in centimeters with clean transforms. In Unreal, X is the model\'s X, Y is its front (Z) and Z is its height'),
  'unreal_static: the side of the model that must point to +X in Unreal (characters and generated props face +z; weapons in the standard position already point to +x)':
    tr('unreal_static: the side of the model that must point to +X in Unreal (characters and generated props face +z; weapons in the standard position already point to +x)'),
  'unreal_static: origin of the mesh, or a point [x, y, z] of the model in meters':
    tr('unreal_static: origin of the mesh, or a point [x, y, z] of the model in meters'),
  'unreal_static: sockets created in the Static Mesh when it is imported':
    tr('unreal_static: sockets created in the Static Mesh when it is imported'),
  'reduce larger textures to this':
    tr('reduce larger textures to this'),
  'embed: inside the FBX; alongside: PNG files next to it, named by their content, so parts cut from one model share one texture (keep them in the same folder when importing). Empty: alongside for unreal_static, where Unreal links them by itself; embed for the rest (choose alongside for a character that goes to Unreal)':
    tr('embed: inside the FBX; alongside: PNG files next to it, named by their content, so parts cut from one model share one texture (keep them in the same folder when importing). Empty: alongside for unreal_static, where Unreal links them by itself; embed for the rest (choose alongside for a character that goes to Unreal)'),
  'folder of the Unreal project, e.g. /Game/Props/Arena (default: /Game/AssetForge/<name>)':
    tr('folder of the Unreal project, e.g. /Game/Props/Arena (default: /Game/AssetForge/<name>)'),
  'OGG/MP3: 1 = best': tr('OGG/MP3: 1 = best'),
  'WAV/FLAC only': tr('WAV/FLAC only'),
  'additive effects: writes color×alpha (use additive blend in the engine)': tr('additive effects: writes color×alpha (use additive blend in the engine)'),
  'also place the scatter instances (trees, rocks, lamps...)': tr('also place the scatter instances (trees, rocks, lamps...)'),
  'aseprite: Phaser load.aseprite / Godot / Unity; texturepacker: atlas hash (Phaser, Pixi)': tr('aseprite: Phaser load.aseprite / Godot / Unity; texturepacker: atlas hash (Phaser, Pixi)'),
  'auto = the format\'s convention (glTF/OBJ Y-up, STL/3MF/PLY Z-up)': tr('auto = the format\'s convention (glTF/OBJ Y-up, STL/3MF/PLY Z-up)'),
  'columns in the grid layout (empty = square)': tr('columns in the grid layout (empty = square)'),
  'convert to these units (default: keep the asset\'s units)': tr('convert to these units (default: keep the asset\'s units)'),
  'dark: composites over a dark background (good for additive effects in GIF)': tr('dark: composites over a dark background (good for additive effects in GIF)'),
  'empty = original (GIF/sheet: 12)': tr('empty = original (GIF/sheet: 12)'),
  'end (s); empty = until the end': tr('end (s); empty = until the end'),
  'extra uniform scale': tr('extra uniform scale'),
  'file format (OBJ comes zipped with its .mtl and textures)': tr('file format (OBJ comes zipped with its .mtl and textures)'),
  'file prefix (empty = asset name)': tr('file prefix (empty = asset name)'),
  'first row with the base sprite standing still': tr('first row with the base sprite standing still'),
  'folder (res://...) where you will put the files in the Godot project': tr('folder (res://...) where you will put the files in the Godot project'),
  'format for every printable file': tr('format for every printable file'),
  'generates .import with loop enabled (Godot 4) for loops': tr('generates .import with loop enabled (Godot 4) for loops'),
  'godot: .gdshader (canvas_item); unity: .shader (ShaderLab); xna: .fx (tModLoader/FNA); glsl: GLSL ES 3.00 (WebGL2); shadertoy: paste into the site; hlsl: pure functions (s&box, Unreal...)': tr('godot: .gdshader (canvas_item); unity: .shader (ShaderLab); xna: .fx (tModLoader/FNA); glsl: GLSL ES 3.00 (WebGL2); shadertoy: paste into the site; hlsl: pure functions (s&box, Unreal...)'),
  'godot: .tscn with CPUParticles2D; unity: JSON + editor script': tr('godot: .tscn with CPUParticles2D; unity: JSON + editor script'),
  'grid columns (empty = square)': tr('grid columns (empty = square)'),
  'hex background color; empty = transparent': tr('hex background color; empty = transparent'),
  'include animations of derived views/directions (2d.view)': tr('include animations of derived views/directions (2d.view)'),
  'include var_02, var_03... (named _01, _02...)': tr('include var_02, var_03... (named _01, _02...)'),
  'loops: blends the last frames into the first ones so it doesn\'t \'jump\'': tr('loops: blends the last frames into the first ones so it doesn\'t \'jump\''),
  'mp4/webm: CRF (lower = better)': tr('mp4/webm: CRF (lower = better)'),
  'nearest upscale': tr('nearest upscale'),
  'nearest upscale (pixel art)': tr('nearest upscale (pixel art)'),
  'nearest upscale (sprites)': tr('nearest upscale (sprites)'),
  'ogg: Godot/Unity/web; wav: Unity/Terraria/FMOD; mp3: web': tr('ogg: Godot/Unity/web; wav: Unity/Terraria/FMOD; mp3: web'),
  'only these clips (default: all)': tr('only these clips (default: all)'),
  'overrides the speed (empty = from the animation)': tr('overrides the speed (empty = from the animation)'),
  'sheet/frames: for 2D engines (sprite sheet with Aseprite JSON)': tr('sheet/frames: for 2D engines (sprite sheet with Aseprite JSON)'),
  'sheet: columns (empty = square)': tr('sheet: columns (empty = square)'),
  'side of each frame in px': tr('side of each frame in px'),
  'side of the top-down picture in the package': tr('side of the top-down picture in the package'),
  'simplify on export if the mesh has more faces': tr('simplify on export if the mesh has more faces'),
  'space between frames': tr('space between frames'),
  'speed of the GIF / JSON': tr('speed of the GIF / JSON'),
  'start (s)': tr('start (s)'),
  'uploaded PNG sprite sheet with the rendered frames (the web UI renders it)': tr('uploaded PNG sprite sheet with the rendered frames (the web UI renders it)'),
  'width (height proportional)': tr('width (height proportional)'),
}

export function exporterTitle(e: Pick<ExporterInfo, 'id' | 'title'>): string {
  return EXPORTERS[e.id]?.title ?? e.title
}

export function exporterDescription(e: Pick<ExporterInfo, 'id' | 'description'>): string {
  return (e.description && EXPORTERS[e.id]?.description) || e.description
}

/** Copy of a params schema with the known `description` texts translated. */
export function translateParamsSchema(schema: JsonSchema): JsonSchema {
  const walk = (v: unknown): unknown => {
    if (Array.isArray(v)) return v.map(walk)
    if (!v || typeof v !== 'object') return v
    const out: Record<string, unknown> = {}
    for (const [k, x] of Object.entries(v)) out[k] = k === 'description' && typeof x === 'string' ? (PARAMS[x] ?? x) : walk(x)
    return out
  }
  return walk(schema) as JsonSchema
}
