// Picks an asset for the map from this project or any other ("other-project:slug"). Value: the reference, or null.
import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Box, X } from 'lucide-react'
import { api, type AssetRow } from '@/core/api'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'
import type { ResolvedRef } from './types'

/** "proj:slug" -> ["proj", "slug"]; "slug" -> [null, "slug"]. */
export function splitRef(ref: string): [string | null, string] {
  const i = ref.indexOf(':')
  return i > 1 && !ref.startsWith('file:') ? [ref.slice(0, i), ref.slice(i + 1)] : [null, ref]
}

/** Reference to an asset of `assetProject` as seen from `project`. */
export function refFor(project: string, assetProject: string, slug: string): string {
  return assetProject === project ? slug : `${assetProject}:${slug}`
}

const USABLE = new Set(['2d', '3d', 'pixel'])

export function AssetRefPicker({ project, value, resolved, onChange, compact, empty }: {
  project: string
  value: string | null
  resolved?: ResolvedRef
  onChange: (v: string | null) => void
  compact?: boolean
  /** What it says with nothing chosen. */
  empty?: string
}) {
  const [open, setOpen] = useState(false)
  const [other, here] = value ? splitRef(value) : [null, '']
  return (
    <div className="flex min-w-0 items-center gap-1">
      <button type="button" onClick={() => setOpen(true)}
        className={cn('flex min-w-0 flex-1 items-center gap-1.5 rounded-md border px-1.5 text-left text-xs hover:bg-muted', compact ? 'h-6' : 'h-8')}
        title={value ?? tr('Choose asset')}>
        {resolved?.preview_url ? <img src={resolved.preview_url} alt="" className={cn('shrink-0 rounded object-contain', compact ? 'size-4' : 'size-6')} />
          : value ? <Box className="size-3.5 shrink-0 text-muted-foreground" /> : null}
        <span className={cn('truncate', !value && 'text-muted-foreground')}>
          {value ? (other ? <><span className="text-muted-foreground">{other}:</span>{here}</> : here) : empty ?? tr('placeholder shape — choose asset')}
        </span>
      </button>
      {value && (
        <Button size="icon-xs" variant="ghost" aria-label={tr('Use placeholder shape')} title={tr('Use placeholder shape')} onClick={() => onChange(null)}><X /></Button>
      )}
      {open && <PickerDialog project={project} initialProject={other ?? project} onClose={() => setOpen(false)} onPick={(v) => { onChange(v); setOpen(false) }} />}
    </div>
  )
}

function PickerDialog({ project, initialProject, onClose, onPick }: { project: string; initialProject: string; onClose: () => void; onPick: (ref: string) => void }) {
  const [source, setSource] = useState(initialProject)
  const [q, setQ] = useState('')
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const assets = useQuery({ queryKey: ['assets', source, q, 'map-picker'], queryFn: () => api.assets(source, { q }) })
  const rows = useMemo(() => (assets.data ?? []).filter((r: AssetRow) => USABLE.has(r.modality)), [assets.data])
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{tr('Choose an asset for the map')}</DialogTitle>
          <DialogDescription>{tr('3D models are placed as models in the engines; images become sprites/billboards. Assets of other projects are referenced as project:slug.')}</DialogDescription>
        </DialogHeader>
        <div className="flex gap-2">
          <NativeSelect value={source} aria-label={tr('Project')} onChange={(e) => setSource(e.target.value)}>
            {(projects.data ?? []).map((p) => <option key={p.slug} value={p.slug}>{p.name || p.slug}{p.slug === project ? ` (${tr('this project')})` : ''}</option>)}
          </NativeSelect>
          <Input value={q} placeholder={tr('Search')} onChange={(e) => setQ(e.target.value)} className="flex-1" />
        </div>
        <div className="grid max-h-[55vh] grid-cols-3 gap-2 overflow-y-auto sm:grid-cols-5">
          {rows.map((r) => (
            <button key={r.slug} type="button" className="group flex flex-col gap-1 rounded-md border p-1 text-left hover:border-primary"
              onClick={() => onPick(refFor(project, source, r.slug))}>
              <div className="flex aspect-square items-center justify-center overflow-hidden rounded bg-muted">
                {r.preview_url
                  ? <img src={r.thumb_url ?? r.preview_url} alt="" loading="lazy" className="max-h-full max-w-full object-contain" />
                  : <Box className="size-6 text-muted-foreground" />}
              </div>
              <span className="truncate text-[11px]">{r.name || r.slug}</span>
              <span className="text-[10px] text-muted-foreground">{r.modality} · {r.kind}</span>
            </button>
          ))}
          {assets.data && rows.length === 0 && <p className="col-span-full text-sm text-muted-foreground">{tr('No 2D, 3D or pixel assets here.')}</p>}
        </div>
      </DialogContent>
    </Dialog>
  )
}
