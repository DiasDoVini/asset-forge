// Names that the server writes in English into a new map (layers and theme materials), translated for display only:
// the document keeps the original, and a name typed by the user shows as typed.
import { tr } from '@/core/i18n'

const NAMES: Record<string, string> = {
  Objects: tr('Objects'), Paths: tr('Paths'), Regions: tr('Regions'), Scatter: tr('Scatter'), Gameplay: tr('Gameplay'), Islands: tr('Islands'), Tunnels: tr('Tunnels'),
  'Ancient stone': tr('Ancient stone'), 'Bank mud': tr('Bank mud'), 'Black marble': tr('Black marble'), 'Canyon rock': tr('Canyon rock'), 'Cathedral flagstone': tr('Cathedral flagstone'),
  'Clay bricks': tr('Clay bricks'), Cobblestone: tr('Cobblestone'), 'Dark moss grass': tr('Dark moss grass'), 'Deep snow': tr('Deep snow'), 'Dirt road': tr('Dirt road'), 'Forest floor': tr('Forest floor'),
  'Frozen gravel': tr('Frozen gravel'), Granite: tr('Granite'), 'Granite slabs': tr('Granite slabs'), 'Graveyard soil': tr('Graveyard soil'), 'Grey rock': tr('Grey rock'), 'Grey snow': tr('Grey snow'),
  Ice: tr('Ice'), 'Icy stone': tr('Icy stone'), Marble: tr('Marble'), Meadow: tr('Meadow'), Moss: tr('Moss'), Mud: tr('Mud'), 'Old flagstone': tr('Old flagstone'), 'Packed earth': tr('Packed earth'),
  'Pale sand': tr('Pale sand'), Pebbles: tr('Pebbles'), 'Red earth': tr('Red earth'), 'River gravel': tr('River gravel'), Sand: tr('Sand'), Sandstone: tr('Sandstone'), Scrubland: tr('Scrubland'),
  Shore: tr('Shore'), 'Slate rock': tr('Slate rock'), 'Slush road': tr('Slush road'), Snow: tr('Snow'), Stones: tr('Stones'), 'Temple floor': tr('Temple floor'), Trail: tr('Trail'),
  'Trodden earth': tr('Trodden earth'), 'Wet cobblestone': tr('Wet cobblestone'), 'Wet mud': tr('Wet mud'),
}
export const shownName = (x: { name?: string | null; id: string }) => NAMES[x.name ?? ''] ?? (x.name || x.id)

export const TERRAIN_SHAPES: Record<string, string> = {
  flat: tr('Flat'), hills: tr('Hills'), mountains: tr('Mountains'), island: tr('Island'), valley: tr('Valley'), plateaus: tr('Plateaus'),
}
