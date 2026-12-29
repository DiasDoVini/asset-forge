import { Badge } from '@/components/ui/badge'
import { tr } from '@/core/i18n'
import type { Use } from './api'

export const USE: Record<Use, { label: string; tone: string }> = {
  open: { label: tr('commercial use OK'), tone: 'text-emerald-300' },
  credit: { label: tr('credit the author'), tone: 'text-sky-300' },
  restricted: { label: tr('commercial use with conditions'), tone: 'text-amber-300' },
  noncommercial: { label: tr('no commercial use'), tone: 'text-red-300' },
  unknown: { label: tr('license not recorded'), tone: 'text-red-300' },
}

export function LicenseBadge({ license }: { license: { name: string; use: Use; note?: string } }) {
  const u = USE[license.use] ?? USE.unknown
  return <Badge variant="outline" className={u.tone} title={[u.label, license.note].filter(Boolean).join('. ')}>{license.name}</Badge>
}
