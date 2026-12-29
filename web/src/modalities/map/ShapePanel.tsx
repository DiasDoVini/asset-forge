// Fields for the shape of a map and what is under it, in the inspector of the editor. Every change is one undo step.
import { useEffect, useRef, useState } from 'react'
import { Loader2, PenLine, Shapes, TriangleAlert } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { tr } from '@/core/i18n'
import { Check, Num, Row, type Commit } from './panels'
import { ShapeDialog } from './ShapeDialog'
import { area, naturalRatio, outlineFor, sizeFor, SQUARE } from './shape'
import { mapApi, type BodyKind, type MapBody, type MapCatalog, type MapDoc, type MapReport, type Outline, type OutlineShape } from './types'

export const NO_BODY: MapBody = { kind: 'none', thickness: null, material: null, bottom_material: null, around: 'void', spill: true }

/** "1.5 ha" from square meters. */
export function areaText(m2: number): string {
  return m2 >= 1e6 ? `${(m2 / 1e6).toFixed(2)} km²` : m2 >= 1e4 ? `${(m2 / 1e4).toFixed(2)} ha` : `${Math.round(m2)} m²`
}

/** Numbers of a ready shape: sides, angle, hole. */
function ShapeNumbers({ outline: o, onChange }: { outline: Outline; onChange: (o: Outline) => void }) {
  return (
    <>
      {o.shape === 'polygon' && <Row label={tr('Sides')}><Num value={o.sides} step={1} min={3} max={64} onChange={(v) => v !== o.sides && onChange({ ...o, sides: Math.round(v ?? 6) })} /></Row>}
      {(o.shape === 'polygon' || o.shape === 'triangle') && <Row label={tr('Turned (degrees)')}><Num value={o.angle} step={5} onChange={(v) => v !== o.angle && onChange({ ...o, angle: v ?? 0 })} /></Row>}
      {o.shape === 'ring' && <Row label={tr('Hole (0..1)')}><Num value={o.hole} step={0.05} min={0.05} max={0.95} onChange={(v) => v !== o.hole && onChange({ ...o, hole: v ?? 0.5 })} /></Row>}
    </>
  )
}

export function ShapeSection({ project, doc, catalog, report, commit, onEdit }: {
  project: string
  doc: MapDoc
  catalog?: MapCatalog
  report?: MapReport
  commit: Commit
  onEdit?: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState(false)
  const [size, setSize] = useState(doc.size)
  const [linked, setLinked] = useState(true)
  const [keep, setKeep] = useState<'place' | 'stretch'>('place')
  useEffect(() => setSize(doc.size), [doc.size])
  const latest = useRef(doc)
  latest.current = doc
  const o = doc.outline ?? SQUARE
  const b = doc.body ?? NO_BODY

  const apply = async (change: Parameters<typeof mapApi.reshape>[2]) => {
    setBusy(true)
    try {
      for (let i = 0; i < 4; i++) {
        const from = latest.current
        const r = await mapApi.reshape(project, from, change)
        if (latest.current !== from) continue // edited meanwhile: once more over the new document
        commit(r.doc)
        const n = Object.values(r.info.outside).reduce((s, v) => s + v.length, 0)
        if (n && !change.remove_outside) toast.warning(tr('{count} things are outside the shape of the map now', { count: n }), { description: tr('Undo goes back; "Remove them" is in the Shape section.') })
        return
      }
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e))
    } finally {
      setBusy(false)
    }
  }
  const upB = (patch: Partial<MapBody>) => apply({ body: { ...b, ...patch } })
  const ratio = doc.size[0] / doc.size[1]
  const natural = naturalRatio(o)
  const uneven = (o.shape === 'triangle' || o.shape === 'polygon' || o.shape === 'circle' || o.shape === 'ring') && Math.abs(ratio / natural - 1) > 0.02
  const outside = report?.checks.find((c) => c.id === 'outline' && !c.ok)
  const resized = size[0] !== doc.size[0] || size[1] !== doc.size[1]
  const presets = (catalog?.materials ?? []).filter((m) => !doc.materials.some((x) => x.id === m.id))

  return (
    <div className="space-y-2" aria-busy={busy}>
      <Row label={tr('Outline')}>
        <NativeSelect size="sm" wrapperClassName="w-full" value={o.shape} disabled={busy} onChange={(e) => apply({ outline: { ...outlineFor(e.target.value as OutlineShape), sides: o.sides, hole: o.hole } })}>
          {(catalog?.shapes ?? []).filter((s) => s.id !== 'custom' || o.shape === 'custom').map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
        </NativeSelect>
      </Row>
      <ShapeNumbers outline={o} onChange={(v) => apply({ outline: v })} />
      <div className="flex gap-1">
        <Button size="xs" variant="outline" className="flex-1" disabled={busy} onClick={() => setDialog(true)}><Shapes />{' '}{tr('Draw or trace…')}</Button>
        {onEdit && <Button size="xs" variant="outline" className="flex-1" onClick={onEdit}><PenLine />{' '}{tr('Edit on the map')}</Button>}
      </div>
      <Row label={tr('Width / length (m)')}>
        <div className="grid grid-cols-2 gap-1">
          <Num value={size[0]} min={4} max={16384} step={5} onChange={(v) => v && setSize([v, linked ? Math.round((v / ratio) * 10) / 10 : size[1]])} />
          <Num value={size[1]} min={4} max={16384} step={5} onChange={(v) => v && setSize([linked ? Math.round(v * ratio * 10) / 10 : size[0], v])} />
        </div>
      </Row>
      <Check label={tr('keep the proportions')} value={linked} onChange={setLinked} />
      {resized && (
        <div className="flex items-center gap-1">
          <NativeSelect size="sm" wrapperClassName="flex-1" aria-label={tr('What is on the map')} value={keep} onChange={(e) => setKeep(e.target.value as 'place' | 'stretch')}>
            <option value="place">{tr('what is on it stays in place')}</option>
            <option value="stretch">{tr('what is on it stretches along')}</option>
          </NativeSelect>
          <Button size="xs" disabled={busy} onClick={() => apply({ size, keep })}>{busy && <Loader2 className="animate-spin" />}{tr('Resize')}</Button>
        </div>
      )}
      {uneven && !resized && <Button size="xs" variant="ghost" disabled={busy} onClick={() => apply({ size: sizeFor(Math.max(...doc.size), natural), keep })}>{tr('Make it regular ({size} m)', { size: sizeFor(Math.max(...doc.size), natural).join(' × ') })}</Button>}
      <p className="text-[11px] text-muted-foreground">{tr('Ground: {area}', { area: areaText(area(o, doc.size)) })}</p>
      {outside && (
        <div className="space-y-1 rounded-md border border-amber-500/50 p-1.5 text-[11px]">
          <p className="flex gap-1"><TriangleAlert className="size-3.5 shrink-0 text-amber-500" />{outside.message}</p>
          <Button size="xs" variant="outline" disabled={busy} onClick={() => apply({ remove_outside: true })}>{tr('Remove them')}</Button>
        </div>
      )}
      <Row label={tr('Under the ground')}>
        <NativeSelect size="sm" wrapperClassName="w-full" value={b.kind} disabled={busy} onChange={(e) => upB({ kind: e.target.value as BodyKind, thickness: null })}>
          {(catalog?.bodies ?? []).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
        </NativeSelect>
      </Row>
      {b.kind !== 'none' && (
        <>
          <Row label={tr('Thickness (m)')} hint={tr('Empty = by size')}><Num value={b.thickness} allowEmpty min={0.1} step={1} onChange={(v) => v !== b.thickness && upB({ thickness: v })} /></Row>
          {b.kind === 'block' && (
            <Button size="xs" variant="ghost" disabled={busy} onClick={() => upB({ thickness: Math.min(...doc.size) })}
              title={tr('As thick as it is wide: a square map becomes a cube, a circle a cylinder')}>{tr('As thick as it is wide')}</Button>
          )}
          <Row label={tr('Walls')}>
            <NativeSelect size="sm" wrapperClassName="w-full" value={b.material ?? ''} disabled={busy} onChange={(e) => upB({ material: e.target.value || null })}>
              <option value="">{tr('cut of the ground')}</option>
              <optgroup label={tr('Materials of the map')}>{doc.materials.map((m) => <option key={m.id} value={m.id}>{m.name || m.id}</option>)}</optgroup>
              <optgroup label={tr('Other materials')}>{presets.map((m) => <option key={m.id} value={m.id}>{m.title}</option>)}</optgroup>
            </NativeSelect>
          </Row>
        </>
      )}
      <Row label={tr('Around it')}>
        <NativeSelect size="sm" wrapperClassName="w-full" value={b.around} disabled={busy} onChange={(e) => upB({ around: e.target.value as MapBody['around'] })}>
          <option value="void">{tr('nothing')}</option>
          <option value="water">{tr('sea to the horizon')}</option>
        </NativeSelect>
      </Row>
      {doc.paths.some((p) => p.kind === 'river' || p.kind === 'stream') && (doc.outline || doc.body) && (
        <Check label={tr('rivers fall off the edge')} value={b.spill} onChange={(v) => upB({ spill: v })} />
      )}
      {dialog && <ShapeDialog project={project} onClose={() => setDialog(false)}
        onPick={(d) => apply({ outline: d.outline, size: sizeFor(Math.max(...doc.size), d.ratio) })} />}
    </div>
  )
}
