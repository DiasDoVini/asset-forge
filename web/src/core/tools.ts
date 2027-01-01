// The tools (pipelines) by what the person wants to do. The Create page, the tool form and the Transform menu read
// everything from here; a pipeline that is not listed (a new one, a plugin) still shows up under "All tools".
import type { ComponentType } from 'react'
import { BrickWall, Box, Clapperboard, Flame, Grid2x2, Image, Map, Music, PersonStanding, Volume2 } from 'lucide-react'
import type { AssetVersion, PipelineInfo } from './api'
import { pipelineTitle } from './i18n/pipelines'
import { tr } from '@/core/i18n'

/** One way of reaching a goal: a pipeline, a page of the project, or a dialog the Create page knows how to open. */
export type Method = { title: string; hub?: string /* shorter name on the Create card; '' leaves it out there */; pipeline?: string; page?: string; dialog?: 'sprite' }
export type Goal = { id: string; mod: string; icon: ComponentType<{ className?: string }>; title: string; description: string; methods: Method[] }

export const GOALS: Goal[] = [
  { id: 'image', mod: '2d', icon: Image, title: tr('Image'), description: tr('A character, item, scene or icon from a text'), methods: [
    { title: tr('From a text'), pipeline: '2d.text2d' }, { title: tr('From an image'), pipeline: '2d.image2d' },
    { title: tr('In the style of a Soul'), pipeline: '2d.soul' }, { title: tr('With my checkpoint'), pipeline: '2d.checkpoint' }] },
  { id: 'model', mod: '3d', icon: Box, title: tr('3D model'), description: tr('An object ready for the game, from an image or a text'), methods: [
    { title: tr('From an image'), pipeline: '3d.image_to_3d' }, { title: tr('From a text'), pipeline: '3d.text_to_3d' },
    { title: tr('By script (exact shapes)'), pipeline: '3d.script' },
    { title: tr('Image with Meshy / Tripo'), hub: tr('In the cloud (Meshy / Tripo)'), pipeline: '3d.cloud_image_to_3d' }, { title: tr('Text with Meshy / Tripo'), hub: '', pipeline: '3d.cloud_text_to_3d' }] },
  { id: 'character', mod: '3d', icon: PersonStanding, title: tr('Character'), description: tr('A 3D character with skeleton and animations'), methods: [
    { title: tr('Part by part'), pipeline: '3d.character_parts' }, { title: tr('Quick, from a concept'), pipeline: '3d.character' }, { title: tr('I already have the model'), pipeline: '3d.character_rig' }] },
  { id: 'map', mod: 'map', icon: Map, title: tr('Map'), description: tr('Arena, dungeon, open world or VR map, editable'), methods: [
    { title: tr('Choose a layout'), page: 'map/new' }] },
  { id: 'pixel', mod: 'pixel', icon: Grid2x2, title: tr('Sprite and pixel art'), description: tr('Pixel art made by AI or drawn by you'), methods: [
    { title: tr('From a text'), pipeline: '2d.text2pixel' }, { title: tr('Draw it'), page: 'pixel/new' }, { title: tr('Blank sprite'), dialog: 'sprite' }] },
  { id: 'texture', mod: '2d', icon: BrickWall, title: tr('Texture'), description: tr('Ground, walls and materials that repeat without seams'), methods: [
    { title: tr('Seamless texture'), pipeline: '2d.seamless' }, { title: tr('PBR material'), pipeline: '2d.material' }] },
  { id: 'sfx', mod: 'audio', icon: Volume2, title: tr('Sound effect'), description: tr('Steps, hits, clicks and ambience'), methods: [
    { title: tr('From a text'), pipeline: 'audio.sfx' }, { title: tr('Retro'), pipeline: 'audio.retro' }] },
  { id: 'music', mod: 'audio', icon: Music, title: tr('Music'), description: tr('Soundtracks and loops'), methods: [
    { title: tr('From a text'), pipeline: 'audio.music' }] },
  { id: 'effect', mod: 'vfx', icon: Flame, title: tr('Visual effect'), description: tr('Magic, fire, portals: particles and shaders'), methods: [
    { title: tr('Particles'), pipeline: 'vfx.particles' }, { title: tr('Shader'), pipeline: 'vfx.shader' }, { title: tr('Effect texture'), pipeline: 'vfx.texture' }] },
  { id: 'video', mod: 'video', icon: Clapperboard, title: tr('Video'), description: tr('A short clip from an image or a text'), methods: [
    { title: tr('From an image'), pipeline: 'video.animate' }, { title: tr('From a text'), pipeline: 'video.generate' }] },
]

export type Purpose = 'make' | 'edit' | 'animate' | 'game' | 'advanced'
export const PURPOSES: { id: Purpose; title: string }[] = [
  { id: 'make', title: tr('Create from scratch') },
  { id: 'edit', title: tr('Edit') },
  { id: 'animate', title: tr('Animate') },
  { id: 'game', title: tr('Prepare for the game') },
  { id: 'advanced', title: tr('Advanced') },
]

const IDS: Record<Exclude<Purpose, 'make'>, string[]> = {
  edit: ['2d.edit', '2d.recolor', '2d.remove_bg', '2d.enhance', '2d.view', '2d.pixelize', '2d.slice', '2d.anim_edit', '3d.edit', '3d.ai_edit',
    '3d.refine_region', '3d.cut', '3d.flatten', '3d.recolor', '3d.texture_ai', '3d.cloud_texture', '3d.transform', 'audio.edit', 'audio.variation', 'audio.mix', 'vfx.shader_edit',
    'vfx.particles_edit', 'video.extend', 'video.edit', 'video.regen_segment', 'map.fill', 'map.textures', 'map.kit', 'map.link', 'pixel.fit'],
  animate: ['2d.animate', '3d.rig', '3d.skeleton', '3d.animate', '3d.character_rig', '3d.retarget', '3d.cloud_rig', 'video.from_animation', 'pixel.poses'],
  game: ['3d.simplify', '3d.lowpoly', '3d.repair', '3d.cloud_remesh', '3d.bake_pbr', '3d.unwrap', '3d.convert', '3d.print', '3d.split',
    '2d.atlas', '2d.normalmap', 'pixel.autotile', 'pixel.slice', 'pixel.parallax'],
  advanced: ['2d.contact_sheet', 'map.build', 'map.generate', '3d.from_raw', '3d.apply_texture', '2d.anim_frame', 'pixel.map',
    '3d.character_ref', '3d.character_assemble', '3d.character_finish'],
}

/** Tools that have their own page and make no sense as a form. */
const OWN_PAGE = ['library.add', 'library.import_pack']
export const listed = (p: PipelineInfo) => !OWN_PAGE.includes(p.id)

/** Tools with a guided screen: a tab of the page of the asset they start from. */
const GUIDED: Record<string, string> = { '3d.character_parts': 'character-parts' }
export const isGuided = (id: string) => id in GUIDED

/** Where a tool opens for an asset (slug@v002): its guided screen when it has one, else the form. */
export function toolUrl(project: string, id: string, ref: string): string {
  if (!isGuided(id)) return `/p/${project}/generate?pipeline=${id}&input=${ref}`
  const [slug, version] = ref.split('@v')
  return `/p/${project}/a/${slug}${version ? `/${Number(version)}` : ''}?tab=${GUIDED[id]}`
}

const goalOf = (id: string) => GOALS.find((g) => g.methods.some((m) => m.pipeline === id))

export function purposeOf(p: PipelineInfo): Purpose {
  for (const k of ['edit', 'animate', 'game', 'advanced'] as const) if (IDS[k].includes(p.id)) return k
  if (goalOf(p.id)) return 'make'
  return p.requires_input ? 'edit' : 'advanced'
}

/** Where a tool lives, for the page title: its goal ("3D model") or its purpose ("Edit"). */
export function placeOf(id: string | null): string {
  const purpose = (['edit', 'animate', 'game', 'advanced'] as const).find((k) => IDS[k].includes(id ?? ''))
  return goalOf(id ?? '')?.title ?? PURPOSES.find((x) => x.id === purpose)?.title ?? tr('Tool')
}

/** Tools listed next to the open one: the other ways to the same goal, or those with the same purpose and modality. */
export function siblings(p: PipelineInfo, all: PipelineInfo[]): { title: string; tools: { id: string; title: string }[] } {
  const goal = goalOf(p.id)
  if (goal) return { title: goal.title, tools: goal.methods.filter((m) => m.pipeline && all.some((x) => x.id === m.pipeline)).map((m) => ({ id: m.pipeline!, title: m.title })) }
  const purpose = purposeOf(p)
  return {
    title: PURPOSES.find((x) => x.id === purpose)!.title,
    tools: all.filter((x) => x.modality === p.modality && purposeOf(x) === purpose).map((x) => ({ id: x.id, title: pipelineTitle(x) })),
  }
}

const PINNED: Record<string, string[]> = {
  '2d': ['2d.edit', '2d.remove_bg', '3d.image_to_3d', '2d.enhance'],
  '3d': ['3d.character_rig', '3d.texture_ai', '3d.simplify', '3d.repair'],
  audio: ['audio.edit', 'audio.variation'],
  map: ['map.fill', 'map.textures'],
  vfx: ['vfx.particles_edit', 'vfx.shader_edit'],
  video: ['video.extend', 'video.edit'],
}
/** They start from a picture (a concept), so a finished model does not offer them. */
const FROM_PICTURE = new Set(['3d.image_to_3d', '3d.cloud_image_to_3d', '3d.character', '3d.character_parts'])
const CROSSINGS: Record<string, string[]> = { '2d': ['3d.image_to_3d', '3d.character_parts', '3d.character', '3d.cloud_image_to_3d', 'video.animate', 'pixel.fit'] }

/** What can be done with an asset: the usual tools first, the rest by purpose. */
export function transformsFor(asset: Pick<AssetVersion, 'modality' | 'kind'>, all: PipelineInfo[]): { title: string; tools: PipelineInfo[] }[] {
  const mod = asset.modality
  if (asset.kind === 'hdri') return []   // a sky is only looked at and exported
  const usable = all.filter((p) => p.accepts_input && listed(p) && purposeOf(p) !== 'advanced' && !(mod === '3d' && FROM_PICTURE.has(p.id)) && (p.modality === mod || (p.modality === 'library' && asset.kind === 'mesh') || CROSSINGS[mod]?.includes(p.id)))
  const pinned = (PINNED[mod] ?? []).flatMap((id) => usable.filter((p) => p.id === id))
  const rest = usable.filter((p) => !pinned.includes(p))
  return [
    { title: tr('Most used'), tools: pinned },
    ...PURPOSES.map((x) => ({ title: x.id === 'make' ? tr('Turn into') : x.title, tools: rest.filter((p) => purposeOf(p) === x.id) })),
  ].filter((g) => g.tools.length)
}

/** Parameters shown right away in the tool form; the others go under "Advanced settings". */
const ESSENTIAL = new Set(['prompt', 'instruction', 'size', 'width', 'height', 'generator', 'model', 'duration', 'seconds', 'style', 'theme', 'layout', 'template',
  'count', 'asset_type', 'preset', 'sound_type', 'lyrics', 'reference_assets', 'references', 'animations', 'target_faces', 'scale', 'method', 'view', 'end_image',
  'aspect', 'assets', 'checkpoint', 'loras', 'provider', 'mask', 'frames', 'materials', 'kit'])

export function essentialFields(p: PipelineInfo): Set<string> {
  const names = Object.keys(p.params_schema.properties ?? {}).filter((n) => n !== 'input_asset')
  const required = p.params_schema.required ?? []
  const picked = names.filter((n) => required.includes(n) || ESSENTIAL.has(n))
  return new Set(picked.length ? picked : names.slice(0, 4))
}
