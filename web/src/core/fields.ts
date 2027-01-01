// Readable names for the parameters of the tools (the schema only has the Python names).
import { tr } from '@/core/i18n'

const LABELS: Record<string, string> = {
  prompt: tr('Description'), instruction: tr('What to change'), negative: tr('What to avoid'), seed: tr('Seed (repeats a result)'), transparent: tr('Transparent background'),
  pixelize: tr('Turn into pixel art'), pixel_size: tr('Size in pixels'), pixel_colors: tr('Number of colors'), asset_type: tr('What it is'), width: tr('Width'),
  height: tr('Height'), steps: tr('Steps (quality)'), use_style: tr('Use the project style'), raw_prompt: tr('Use the text exactly as written'), engine: tr('Engine'),
  checkpoint: tr('Model (checkpoint)'), loras: 'LoRAs', cfg: tr('Prompt strength (CFG)'), sampler: 'Sampler', scheduler: 'Scheduler', use_refs: tr('Use the project references'),
  reference_assets: tr('Extra references'), megapixels: tr('Resolution (megapixels)'), keep_style: tr('Keep the style'), mask: tr('Mask'), method: tr('Method'), scale: tr('Scale factor'),
  model: tr('Model'), threshold: tr('Threshold'), trim: tr('Trim the empty edges'), padding: tr('Margin'), mode: tr('Mode'), size: tr('Size'), colors: tr('Colors'),
  palette: tr('Palette'), dither: 'Dithering', outline: tr('Outline'), duration: tr('Duration (seconds)'), seconds: tr('Seconds'), fps: tr('Frames per second'), loop: tr('Loop'),
  preset: tr('Preset'), frames: tr('Frames'), view: tr('View'), generator: tr('Generator'), target_faces: tr('Triangle limit'), keep_raw: tr('Keep the original mesh'),
  image_steps: tr('Steps of the image'), sound_type: tr('Kind of sound'), variations: tr('Variations'), quality: tr('Quality'), normalize: tr('Normalize the volume'),
  mono: 'Mono', trim_silence: tr('Trim the silence'), fade_out_ms: tr('Fade out (ms)'), lyrics: tr('Lyrics'), bpm: 'BPM', key: tr('Key'), time_signature: tr('Time signature'),
  language: tr('Language'), strength: tr('Strength'), template: tr('Layout'), theme: tr('Theme'), density: tr('Density'), resolution: tr('Resolution'), name: tr('Name'),
  animations: tr('Animations'), rig: tr('Skeleton'), texture: tr('Texture'), format: tr('Format'), aspect: tr('Aspect ratio'), end_image: tr('Last frame'),
  first_frame: tr('First frame'), assets: 'Assets', references: tr('References'), amount: tr('Amount'), speed: tr('Speed'), blend: tr('Blending'), strategy: tr('Strategy'),
  // 3D and characters
  code: tr('Script (optional)'), unit: tr('Unit'), review: tr('Rounds of improvement'),
  remove: tr('What to take off'), loose_clothing: tr('Loose clothing'), extract: tr('Pieces to make separately'), notes: tr('Notes for the AI'), mannequin: tr('Use a mannequin as the pose'),
  sets: tr('Movements'), names: tr('Other movements'), root_motion: tr('Move the character along'), naming: tr('Bone names'), fingers: tr('Finger bones'), mesh_fix: tr('Mesh fix'),
  binding: tr('How the skin follows the bones'), facing: tr('Direction it faces'), check: tr('Check the movements'), fix_depth_tilt: tr('Straighten long objects'),
  remove_background: tr('Remove the background'), side_views: tr('Other views'), strip_outline: tr('Remove the outline'), ratio: tr('Part to keep'), preserve_uv: tr('Keep the texture'),
  preserve_boundary: tr('Keep the open edges'), octree_resolution: tr('Detail'), upscale: tr('Enlarge the image first'), margin: tr('Margin'), source_image: tr('Source image'),
  views: tr('Views'), paint_views: tr('Number of views'), pbr: tr('Relief, metal and roughness maps'), roughness: tr('Roughness'), metallic: tr('Metal'), parts: tr('Parts'), pivot: tr('Base point'),
  replace: tr('Replace the current ones'), max_colors: tr('Number of colors'), use_project_palette: tr('Use the project palette'), orientation_only: tr('Only fix inside-out faces'),
  reconstruct_surface: tr('Rebuild the surface'), max_hole_edges: tr('Largest hole to close'), min_component_ratio: tr('Remove loose pieces smaller than'), target_height: tr('Final height'),
  cleanup: tr('Cleanup'), smooth: tr('Smooth'), keep_colors: tr('Keep the colors'), hard_edges: tr('Hard edges'), lanes: tr('Lanes'), kit: tr('Models of the map'), use_llm: tr('Let the AI interpret the text'),
  // export
  units: tr('Units'), up_axis: tr('Axis that points up'), max_faces: tr('Triangle limit'), clips: tr('Animations'), columns: tr('Columns'), include_scatter: tr('Include the scattered objects'),
  topdown_size: tr('Size of the top view (px)'), include_nav: tr('Include the walkable area'), texture_size: tr('Texture size (px)'), include_lods: tr('Include the simpler models for distance'),
  pixels_per_meter: tr('Pixels per meter'), tile_size: tr('Tile size (px)'), labels: tr('Names of the objects'), objects: tr('Objects'), channels: tr('Channels'), sample_rate: tr('Sample rate'),
  bit_depth: tr('Bit depth'), gain_db: tr('Gain (dB)'), start: tr('Start (s)'), end: tr('End (s)'), target: tr('Engine'), prefix: tr('File prefix'), background: tr('Background'),
  include_variations: tr('Include the variations'), include_base: tr('Include the still sprite'), include_views: tr('Include the other views'),
  // pieces, colors and engines
  color: tr('Color'), hue: tr('Hue (0 to 360)'), tolerance: tr('Width of the range'), min_saturation: tr('Leave grays alone below'),
  brightness: tr('Brightness range'), softness: tr('Soft edge'), to: tr('New color'), range: tr('Color to change'),
  region: tr('Only in this area'), preview_only: tr('Only show what would change'), versions_of: tr('All versions of'), cell: tr('Size of each picture'),
  numbers: tr('Number them'), plane: tr('Cut with a plane'), box: tr('Cut with a box'), rest: tr('What is left of the model'),
  cap_color: tr('Color of the cut'), center: tr('Center (X, Y, Z in meters)'), out: tr('Side it sticks out to'), inset: tr('Press deeper by'),
  rotation: tr('Rotation (degrees)'), point: tr('Point (X, Y, Z in meters)'), normal: tr('Direction of the piece'), orient: tr('Direction it points to'),
  bake: tr('Paint the texture again'), code_file: tr('Script file'), subject: tr('What it is'), purpose: tr('Use'),
  front: tr('Side that points to +X'), sockets: 'Sockets', textures: tr('Textures'), folder: tr('Folder'),
}

export function fieldLabel(name: string) {
  if (LABELS[name]) return LABELS[name]
  const s = name.replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

const OPTIONS: Record<string, string> = {
  object: tr('Object'), character: tr('Character'), creature: tr('Creature'), tile: tr('Ground tile'), icon: tr('Icon'), ui: tr('Interface'), background: tr('Background'),
  effect: tr('Effect'), free: tr('Free (no preparation)'), building: tr('Building'), vehicle: tr('Vehicle'), weapon: tr('Weapon'), standard: tr('Standard'), detailed: tr('Detailed'),
  extreme: tr('Maximum'), high: tr('High'), ultra: tr('Ultra'), impact: tr('Impact'), whoosh: tr('Swing (whoosh)'), foley: tr('Foley (steps, cloth)'), magic: tr('Magic'), explosion: tr('Explosion'),
  ambience: tr('Ambience'), voice_fx: tr('Voice'), sfx: tr('General effect'), none: tr('None'), auto: tr('Automatic'),
  basic: tr('Basic'), combat: tr('Combat'), social: tr('Social'), all: tr('All'), fit: tr('Adjusted to the body'), keep: tr('As it is'), remove: tr('Take off'), clean: tr('Clean'), rebuild: tr('Rebuild'),
  center: tr('Center'), bottom_center: tr('Center of the base'), stereo: tr('Stereo'), row: tr('Row'), column: tr('Column'), grid: tr('Grid'),
  surface: tr('Surface'), volume: tr('Volume'), fast: tr('Fast'), sheet: tr('Sheet'), frames: tr('Frames'),
  as_image: tr('As in the picture'), long_axis_x: tr('Length along X (weapons)'), front: tr('Front'), back: tr('Back'), left: tr('Its left'),
  right: tr('Its right'), up: tr('Up'), down: tr('Down'), asset: tr('A new asset'), version: tr('A new version'),
  animated: tr('With animations'), auto_rig: tr('For automatic rigging'), unreal_static: tr('Static Mesh for Unreal'), embed: tr('Inside the file'), alongside: tr('Next to the file'),
  draw: tr('Draw it'), guess: tr('Let the AI guess'),
}
/** Readable name of a choice; technical values (sizes, formats, engines) stay as they are. */
export const optionLabel = (value: string) => OPTIONS[value] ?? value
