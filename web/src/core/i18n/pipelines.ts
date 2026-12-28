// Pipeline titles shown in the UI (the server still sends some in English; the id stays the same).
import { tr } from '@/core/i18n'

const TITLES: Record<string, string> = {
  'library.add': tr('Add from the library'),
  'library.import_pack': tr('Import a downloaded pack'),
  'library.apply_material': tr('Apply a material to a model'),
  '2d.text2d': tr('Text → 2D'),
  '2d.text2pixel': tr('Text → pixel art'),
  '2d.checkpoint': tr('Text → 2D (checkpoint)'),
  '2d.image2d': tr('Image → 2D'),
  '2d.edit': tr('Edit 2D'),
  '2d.enhance': tr('Enhance / upscale 2D'),
  '2d.pixelize': tr('Pixelize'),
  '3d.text_to_3d': tr('Text → 3D'),
  '3d.image_to_3d': tr('Image → 3D'),
  '3d.cloud_text_to_3d': tr('Text → 3D (Meshy / Tripo)'),
  '3d.cloud_image_to_3d': tr('Image → 3D (Meshy / Tripo)'),
  '3d.cloud_texture': tr('Texture (Meshy / Tripo)'),
  '3d.cloud_remesh': tr('Retopology (Meshy / Tripo)'),
  '3d.cloud_rig': tr('Rig + animations (Meshy / Tripo)'),
  '3d.from_raw': tr('Regenerate from raw'),
  '3d.edit': tr('Edit mesh'),
  '3d.ai_edit': tr('Edit with AI'),
  '3d.refine_region': tr('Refine region'),
  '3d.unwrap': tr('Prepare for painting (UV)'),
  '3d.texture_ai': tr('AI texture'),
  '3d.apply_texture': tr('Apply painted textures'),
  '3d.bake_pbr': tr('PBR maps'),
  '3d.rig': tr('Part-based rig'),
  '3d.skeleton': tr('Skeleton (skinning)'),
  '3d.animate': tr('Animate'),
  '3d.character': tr('Character → animatable (AI)'),
  '3d.character_rig': tr('Character rig + animations'),
  '3d.retarget': tr('Library animations'),
  '3d.simplify': tr('Simplify'),
  '3d.lowpoly': 'Low poly',
  '3d.repair': tr('Repair'),
  '3d.transform': tr('Transform'),
  '3d.convert': tr('Convert'),
  '3d.print': tr('Optimize for printing'),
  '3d.split': tr('Split for printing'),
  'audio.sfx': tr('Text → sound effect'),
  'audio.music': tr('Text → music'),
  'pixel.map': 'Pixel map → sprite',
  'vfx.shader': tr('Text → shader'),
  'vfx.particles': tr('Text → particles'),
  'video.generate': tr('Text → video'),
}

export function pipelineTitle(p: { id: string; title: string } | string, fallback?: string): string {
  if (typeof p === 'string') return TITLES[p] ?? fallback ?? p
  return TITLES[p.id] ?? p.title
}
