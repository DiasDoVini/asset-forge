// One plain sentence per tool and short hints for its fields. The server's own description stays available under
// "How it works"; it is written for agents and names engines, ports and setting keys.
import type { JsonSchema, PipelineInfo } from './api'
import { language, tr } from '@/core/i18n'

const SUMMARY: Record<string, string> = {
  '2d.text2d': tr('Describe it and get an image in the style of the project.'),
  '2d.text2pixel': tr('Describe it and get pixel art with a clean grid and few colors.'),
  '2d.checkpoint': tr('Creates with an image model that you installed, with LoRAs if you want.'),
  '2d.image2d': tr('Redraws a photo, sketch or render in the style of the project.'),
  '2d.soul': tr('Creates in the style of the Soul attached to the project.'),
  '2d.edit': tr('Say what to change and the AI edits the image.'),
  '2d.recolor': tr('Turns one color into another, keeping light and shadow.'),
  '2d.contact_sheet': tr('Puts several images or versions side by side to compare them.'),
  '2d.enhance': tr('More resolution and sharpness, without changing the drawing.'),
  '2d.remove_bg': tr('Cuts out the subject and leaves the background transparent.'),
  '2d.pixelize': tr('Turns any image into clean pixel art.'),
  '2d.animate': tr('Describe the action and the sprite moves, frame by frame.'),
  '2d.anim_frame': tr('Redoes one frame of the animation.'),
  '2d.anim_edit': tr('Reorders, repeats or removes frames and changes the speed.'),
  '2d.view': tr('The same character or item seen from another side.'),
  '2d.slice': tr('Separates the sprites of a sheet.'),
  '2d.seamless': tr('A texture that repeats without a visible seam.'),
  '2d.material': tr('Relief, shine and shadow maps for a texture to react to light.'),
  '2d.normalmap': tr('Makes a sprite react to the 2D lights of the engine.'),
  '2d.atlas': tr('Joins several sprites into one image, ready for the engine.'),
  '3d.text_to_3d': tr('Describe an object: it becomes an image and then a 3D model.'),
  '3d.image_to_3d': tr('Turns an image into a 3D model with texture.'),
  '3d.from_raw': tr('Redoes the final model from the detailed original.'),
  '3d.edit': tr('Moves, cuts, joins and mirrors the model.'),
  '3d.ai_edit': tr('Say what to change and the AI redoes the model.'),
  '3d.refine_region': tr('More detail in one region, such as the face or the hands.'),
  '3d.cut': tr('Takes a piece off the model, such as a wheel or a magazine, and closes both sides.'),
  '3d.flatten': tr('Removes something that sticks out and should not be there, such as a backpack the AI invented.'),
  '3d.recolor': tr('Turns one color of the texture into another, keeping light and shadow.'),
  '3d.unwrap': tr('Opens the surface of the model so it can be painted.'),
  '3d.texture_ai': tr('Colors the model from its original image.'),
  '3d.apply_texture': tr('Puts painted images back on the model.'),
  '3d.bake_pbr': tr('Adds relief, metal and roughness maps to the texture.'),
  '3d.rig': tr('Separates the parts that move, such as the lid of a chest.'),
  '3d.skeleton': tr('Gives the model a skeleton that bends it smoothly.'),
  '3d.animate': tr('Creates a movement by keyframes, presets or description.'),
  '3d.character_parts': tr('Builds a detailed game character from a concept picture: head, body and items apart, then skeleton, animations and game files.'),
  '3d.character_ref': tr('Draws a clean picture of one part of a character, ready to become 3D.'),
  '3d.character_assemble': tr('Puts a head, a body and items together in one model.'),
  '3d.character_finish': tr('Gives an assembled character its skeleton, animations and lighter versions.'),
  '3d.character': tr('From a drawing to a 3D character that walks, runs and fights.'),
  '3d.character_rig': tr('Skeleton and animations for a character model that is standing.'),
  '3d.retarget': tr('Adds ready-made movements to a character with a skeleton.'),
  '3d.cloud_text_to_3d': tr('A 3D model from a text, made by a paid service with your key and credits.'),
  '3d.cloud_image_to_3d': tr('A 3D model from an image, made by a paid service with your key and credits.'),
  '3d.cloud_texture': tr('A new texture, made by a paid service with your key and credits.'),
  '3d.cloud_remesh': tr('A cleaner mesh, made by a paid service with your key and credits.'),
  '3d.cloud_rig': tr('Skeleton and animations, made by a paid service with your key and credits.'),
  '3d.simplify': tr('Fewer triangles, keeping the shape and the texture.'),
  '3d.lowpoly': tr('A stylized version with flat faces and few colors.'),
  '3d.repair': tr('Closes holes and removes broken or loose pieces.'),
  '3d.transform': tr('Changes size, rotation and the point where the model stands.'),
  '3d.convert': tr('Saves the model in another format.'),
  '3d.print': tr('Closes, scales and turns the model for a 3D printer.'),
  '3d.split': tr('Cuts the model into parts that fit the printer.'),
  'audio.sfx': tr('Describe the sound and get a few takes to choose from.'),
  'audio.music': tr('Describe the music: a theme, a loop or a song with lyrics.'),
  'audio.retro': tr('Coins, lasers and jumps of old video games, instantly.'),
  'audio.variation': tr('Other versions of the same sound or music.'),
  'audio.edit': tr('Cuts, fades, changes speed and adds effects.'),
  'audio.mix': tr('Joins several sounds into one.'),
  'map.generate': tr('Builds a whole map from a layout and a theme.'),
  'map.fill': tr('Describe what is missing and the map fills up: trees, rocks, lamps…'),
  'map.link': tr('Chooses which of your models stand in for each kind of object.'),
  'map.kit': tr('Dresses the map with a ready-made set of models.'),
  'map.textures': tr('Creates the textures of the ground in the style of the project.'),
  'pixel.fit': tr('Fits an image into the exact size and colors of a sprite.'),
  'pixel.autotile': tr('Draws all the edges of a tile from its center.'),
  'pixel.poses': tr('Draws the poses of an enemy on one sheet.'),
  'pixel.slice': tr('Separates the pieces of a character drawn in one image.'),
  'pixel.parallax': tr('A background layer that repeats sideways.'),
  'vfx.particles': tr('Fire, smoke, sparks or rain, from a description.'),
  'vfx.particles_edit': tr('Changes amount, speed, size and colors of the particles.'),
  'vfx.shader': tr('An animated effect, such as a portal or a shield, from a description.'),
  'vfx.shader_edit': tr('Changes an effect by its values, its code or a description.'),
  'vfx.texture': tr('Smoke, sparks and glows to use in particles.'),
  'video.generate': tr('Describe the scene and get a short clip.'),
  'video.animate': tr('Brings an image to life.'),
  'video.extend': tr('Continues the video from where it ends.'),
  'video.edit': tr('Cuts, speeds up, joins and adds sound.'),
  'video.regen_segment': tr('Redoes only a part of the video.'),
  'video.from_animation': tr('Turns a sprite animation into a video file.'),
}
export const toolSummary = (p: PipelineInfo) => SUMMARY[p.id] ?? p.description

// by "tool.field", then "modality.field"
const HINTS: Record<string, string> = {
  '2d.prompt': tr('Only what should appear; the style of the project is added by itself.'),
  '2d.pixelize': tr('Empty follows the style of the project.'),
  '2d.transparent': tr('Empty decides by the kind of asset.'),
  '3d.target_faces': tr('Empty uses the limit of the project; 0 keeps everything.'),
  '3d.simplify.ratio': tr('Keep only this part of the triangles: 0.5 is half.'),
  '3d.flatten.center': tr('The preview shows the axes: X to the side, Y up, Z to the front.'),
  '3d.flatten.size': tr('Width, height and depth of a box around it; leave some of the good surface outside.'),
  '3d.cut.plane': tr('The piece is the side that the direction points to. Use this or the box.'),
  '3d.cut.box': tr('The piece is what is inside the box. Use this or the plane.'),
  '3d.cut.pivot': tr('keep, center, bottom_center or a point such as 0, 1, 0.'),
  '3d.recolor.preview_only': tr('Shows the affected area in pink before you change anything.'),
  '2d.recolor.preview_only': tr('Shows the affected area in pink before you change anything.'),
  '3d.image_to_3d.remove': tr('Things in the picture that must not become part of the model, such as the rifle in his hands.'),
  '3d.orient': tr('Automatic lays weapons along X, always the same way.'),
  '3d.simplify.bake': tr('Empty does it only when the texture would tear.'),
  '3d.height': tr('In the units of the project; empty uses the usual height.'),
  '3d.keep_raw': tr('Lets you redo or add relief later without generating again.'),
  '3d.fix_depth_tilt': tr('For staffs and swords that come out leaning.'),
  '3d.text_to_3d.prompt': tr('One object, without background; the style of the project is added by itself.'),
  '3d.remove_background': tr('Empty cuts it out only when needed.'),
  '3d.strip_outline': tr('Removes the white border of sticker-like images.'),
  '3d.raw_prompt': tr('Without the texts that the tool usually adds.'),
  '3d.use_style': '',
  '3d.image_steps': '',
  '3d.seed': '',
  '3d.format': tr('Empty keeps the format of the project.'),
  '3d.preserve_uv': tr('Keeps the texture in place.'),
  '3d.preserve_boundary': tr('Does not touch open edges.'),
  '3d.character.remove': tr('What gets in the way of moving: weapons, capes, bags. The rest stays.'),
  '3d.character.loose_clothing': tr('Long robes and skirts can stretch between the legs when walking.'),
  '3d.character.extract': tr('They become separate 3D models, for example: sword, round shield.'),
  '3d.character.notes': tr('For example: keep the helmet.'),
  '3d.character.mannequin': tr('Shows a mannequin to the AI so that the pose comes out right.'),
  '3d.character.texture': '',
  '3d.sets': tr('Groups of ready-made movements.'),
  '3d.names': tr('By name, for example: Walk_Loop.'),
  '3d.root_motion': tr('The character leaves the place when walking; usually off for games.'),
  '3d.naming': tr('Unreal, or Mixamo for Unity.'),
  '3d.fingers': tr('Only for hands with separate fingers.'),
  '3d.mesh_fix': '',
  '3d.binding': tr('Volume helps with long hair and skirts.'),
  '3d.facing': '',
  '3d.check': tr('Reports where the mesh stretches.'),
  '3d.lowpoly.max_colors': '',
  '3d.replace': tr('Removes the current movements first.'),
  'audio.normalize': '',
  'audio.use_style': '',
  'audio.steps': '',
  'video.prompt': tr('The movement: “the dragon spreads its wings and roars”.'),
}

/** Setting keys, ports and file names mean nothing to who is filling in a form. */
const TECHNICAL = /\b(2d|3d|audio|style|printer)\.\w+|:\d{4}\b|\.ps1\b|\brole=|[{}]/
const ENGLISH_ONLY = new Set(['3d', 'map'])   // these packages describe their fields only in English

function plain(tool: PipelineInfo, name: string, text: string): string {
  const own = HINTS[`${tool.id}.${name}`] ?? HINTS[`${tool.modality}.${name}`]
  if (own !== undefined) return own
  if (ENGLISH_ONLY.has(tool.modality) && language() !== 'en') return ''
  const short = text.replace(/\s*\([^()]*\)/g, (m) => (TECHNICAL.test(m) ? '' : m))
  return TECHNICAL.test(short) ? '' : short
}

function rewrite(tool: PipelineInfo, props: Record<string, JsonSchema>, keep: (name: string) => boolean) {
  return Object.fromEntries(Object.entries(props).map(([k, v]) => [k, keep(k) ? v : { ...v, description: plain(tool, k, v.description ?? '') }]))
}

/** The tool's schema with readable hints; fields with their own component (`keep`) get theirs untouched. */
export function readableSchema(tool: PipelineInfo, keep: (name: string) => boolean): JsonSchema {
  const s = tool.params_schema
  return {
    ...s,
    properties: rewrite(tool, s.properties ?? {}, keep),
    ...(s.$defs && { $defs: Object.fromEntries(Object.entries(s.$defs).map(([k, d]) => [k, d.properties ? { ...d, properties: rewrite(tool, d.properties, () => false) } : d])) }),
  }
}
