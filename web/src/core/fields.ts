// Readable names for the parameters of the tools (the schema only has the Python names).
import { tr } from '@/core/i18n'

const LABELS: Record<string, string> = {
  prompt: tr('Description'), instruction: tr('What to change'), negative: tr('What to avoid'), seed: tr('Seed (repeats a result)'), transparent: tr('Transparent background'),
  pixelize: tr('Turn into pixel art'), pixel_size: tr('Size in pixels'), pixel_colors: tr('Number of colors'), asset_type: tr('What it is'), width: tr('Width'),
  height: tr('Height'), steps: tr('Steps (quality)'), use_style: tr('Use the project style'), raw_prompt: tr('Use the text exactly as written'), engine: tr('Engine'),
  checkpoint: tr('Model (checkpoint)'), loras: 'LoRAs', cfg: tr('Prompt strength (CFG)'), sampler: 'Sampler', scheduler: 'Scheduler', use_refs: tr('Use the project references'),
  reference_assets: tr('Extra references'), megapixels: tr('Resolution (megapixels)'), keep_style: tr('Keep the style'), mask: tr('Mask'), method: tr('Method'), scale: tr('Scale'),
  model: tr('Model'), threshold: tr('Threshold'), trim: tr('Trim the empty edges'), padding: tr('Margin'), mode: tr('Mode'), size: tr('Size'), colors: tr('Colors'),
  palette: tr('Palette'), dither: 'Dithering', outline: tr('Outline'), duration: tr('Duration (seconds)'), seconds: tr('Seconds'), fps: tr('Frames per second'), loop: tr('Loop'),
  preset: tr('Preset'), frames: tr('Frames'), view: tr('View'), generator: tr('Generator'), target_faces: tr('Triangle limit'), keep_raw: tr('Keep the original mesh'),
  image_steps: tr('Steps of the image'), sound_type: tr('Kind of sound'), variations: tr('Variations'), quality: tr('Quality'), normalize: tr('Normalize the volume'),
  mono: 'Mono', trim_silence: tr('Trim the silence'), fade_out_ms: tr('Fade out (ms)'), lyrics: tr('Lyrics'), bpm: 'BPM', key: tr('Key'), time_signature: tr('Time signature'),
  language: tr('Language'), strength: tr('Strength'), template: tr('Layout'), theme: tr('Theme'), density: tr('Density'), resolution: tr('Resolution'), name: tr('Name'),
  animations: tr('Animations'), rig: tr('Skeleton'), texture: tr('Texture'), format: tr('Format'), aspect: tr('Aspect ratio'), end_image: tr('Last frame'),
  first_frame: tr('First frame'), assets: 'Assets', references: tr('References'), amount: tr('Amount'), speed: tr('Speed'), blend: tr('Blending'), strategy: tr('Strategy'),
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
}
/** Readable name of a choice; technical values (sizes, formats, engines) stay as they are. */
export const optionLabel = (value: string) => OPTIONS[value] ?? value
