// Identity of each modality: its color token (index.css) and short name. Use the color for icons, dots and small tints.
import type { CSSProperties } from 'react'
import { tr } from '@/core/i18n'

const KNOWN = ['2d', '3d', 'pixel', 'audio', 'map', 'vfx', 'video']

const LABEL: Record<string, string> = {
  '2d': tr('Image'), '3d': '3D', pixel: tr('Pixel art'), audio: tr('Audio'), map: tr('Map'), vfx: tr('Effect'), video: tr('Video'),
  library: tr('Library'),
}

export const modColor = (name: string) => (KNOWN.includes(name) ? `var(--mod-${name})` : 'var(--primary)')
/** Style that sets --mod for the classes `mod-tint`, `text-mod`, `bg-mod`, `border-mod` below it. */
export const modVars = (name: string) => ({ '--mod': modColor(name) }) as CSSProperties
export const modLabel = (name: string) => LABEL[name] ?? name
