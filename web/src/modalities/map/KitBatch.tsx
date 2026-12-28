// The map's own 3D models, made as a set in two steps: a picture of every kind first (seconds each), and the 3D models
// (minutes each) only of the pictures the user keeps. What exists is read from the project, so the set can be
// continued after closing the editor. Each finished model is linked to its objects in the map.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Box, Check, ImagePlus, Loader2, RefreshCw } from 'lucide-react'
import { toast } from 'sonner'
import { api, type Project } from '@/core/api'
import { onForgeEvent } from '@/core/events'
import { tr } from '@/core/i18n'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { mapApi, type KitItem, type MapDoc } from './types'

type Running = Record<string, { id: string; step: 'concept' | 'model'; job: string }> // by item id
type Commit = (d: MapDoc) => void

/** Points the objects (and plants) of a kind at a model. */
export function linkModel(doc: MapDoc, kind: string, team: string | null, ref: string): MapDoc {
  return {
    ...doc,
    objects: doc.objects.map((o) => (o.kind === kind && (team === null || o.team === team) ? { ...o, asset: ref } : o)),
    // plants of a kind can be several base models: one of its own replaces them all
    scatter: team !== null ? doc.scatter : doc.scatter.map((r) => {
      const same = r.items.filter((i) => i.kind === kind)
      if (!same.length) return r
      const one = { ...same[0], asset: ref, weight: same.reduce((s, i) => s + i.weight, 0) }
      return { ...r, items: r.items.flatMap((i) => (i === same[0] ? [one] : i.kind === kind ? [] : [i])) }
    }),
  }
}

/** Whether everything of a kind already points at a model. */
export function usesModel(doc: MapDoc, kind: string, team: string | null, ref: string): boolean {
  const same = (a: string | null | undefined) => a?.split('@')[0] === ref.split('@')[0]
  return doc.objects.every((o) => o.kind !== kind || (team !== null && o.team !== team) || same(o.asset))
    && (team !== null || doc.scatter.every((r) => r.items.every((i) => i.kind !== kind || same(i.asset))))
}

export function KitBatch({ project, doc, commit, getDoc }: { project: Project; doc: MapDoc; commit: Commit; getDoc: () => MapDoc }) {
  const qc = useQueryClient()
  const key = useMemo(() => JSON.stringify([doc.objects.map((o) => [o.kind, o.asset, o.team]), doc.scatter.map((r) => r.items.map((i) => [i.kind, i.asset])), doc.teams, doc.theme_preset, doc.name]), [doc])
  const plan = useQuery({ queryKey: ['map-kit-plan', project.slug, key], queryFn: () => mapApi.kitPlan(project.slug, getDoc()), placeholderData: (old) => old })
  const items = plan.data?.items ?? []
  const [running, setRunning] = useState<Running>({})
  const [skipped, setSkipped] = useState<Set<string>>(new Set())
  const byJob = useRef(new Map<string, { item: KitItem; step: 'concept' | 'model' }>())
  // pictures that are edits of another one, waiting for it
  const waiting = useRef<KitItem[]>([])

  const submit = async (it: KitItem, step: 'concept' | 'model', input: string | null) => {
    const j = it[step]
    const r = await api.submitJob({ project: project.slug, pipeline: j.pipeline, params: { ...j.params, ...(input ? { input_asset: input } : {}) }, asset: j.asset, folder: j.folder, category: j.category })
    byJob.current.set(r.id, { item: it, step })
    setRunning((s) => ({ ...s, [it.id]: { id: it.id, step, job: r.id } }))
  }
  const stop = (id: string) => setRunning((s) => {
    const n = { ...s }
    delete n[id]
    return n
  })
  useEffect(() => onForgeEvent((e) => {
    if (e.type !== 'job') return
    const at = byJob.current.get(e.job.id)
    if (!at || !['done', 'error', 'cancelled'].includes(e.job.status)) return
    byJob.current.delete(e.job.id)
    stop(at.item.id)
    const next = at.step === 'concept' ? waiting.current.filter((w) => w.depends_on === at.item.id) : []
    if (next.length) waiting.current = waiting.current.filter((w) => !next.includes(w))
    if (e.job.status === 'done' && e.job.result) {
      const ref = e.job.result.split('@')[0]
      if (at.step === 'model') commit(linkModel(getDoc(), at.item.kind, at.item.team, ref))
      for (const w of next) void submit(w, 'concept', ref).catch((err) => toast.error(String(err)))
      void qc.invalidateQueries({ queryKey: ['map-kit-plan', project.slug] })
    } else toast.error(tr('{title}: the generation did not finish', { title: at.item.title }))
  })) // re-subscribed every render on purpose: the handler must see the current getDoc/commit

  const concepts = async (list: KitItem[]) => {
    try {
      for (const it of list) {
        const master = it.depends_on ? items.find((x) => x.id === it.depends_on) : undefined
        if (master && (list.includes(master) || !master.concept_ref)) waiting.current.push(it)
        else await submit(it, 'concept', master?.concept_ref ?? null)
      }
      // an edit whose first picture is neither there nor asked for: make that one too
      const missing = [...new Set(waiting.current.map((w) => w.depends_on))].map((id) => items.find((x) => x.id === id)).filter((m): m is KitItem => !!m && !m.concept_ref && !list.includes(m) && !running[m.id])
      for (const m of missing) await submit(m, 'concept', null)
    } catch (e) {
      toast.error(String(e))
    }
  }
  const models = async (list: KitItem[]) => {
    try {
      for (const it of list) await submit(it, 'model', it.concept_ref)
      toast.message(tr('{count} 3D models queued: each one goes into the map when it is ready (then save)', { count: list.length }))
    } catch (e) {
      toast.error(String(e))
    }
  }
  const free = items.filter((i) => !running[i.id] && !skipped.has(i.id))
  const toDraw = free.filter((i) => !i.concept_ref && !i.model_ref)
  const toBuild = free.filter((i) => i.concept_ref && !i.model_ref)
  const ready = free.filter((i) => i.model_ref && !usesModel(doc, i.kind, i.team, i.model_ref))
  const useReady = () => commit(ready.reduce((d, i) => linkModel(d, i.kind, i.team, i.model_ref!), getDoc()))
  if (plan.isLoading) return <p className="text-xs text-muted-foreground">{tr('loading…')}</p>
  if (plan.isError) return <p className="text-xs text-destructive">{String(plan.error)}</p>
  if (!items.length) return <p className="text-xs text-emerald-500">{tr('Every kind has a model of its own.')}</p>
  return (
    <div className="space-y-2">
      <p className="text-[11px] text-muted-foreground">{tr('First a picture of each item in the map\'s style, in seconds. Untick what you do not want, redo what came out wrong, and only then make the 3D models, which take minutes each.')}</p>
      <div className="grid grid-cols-3 gap-1.5">
        {items.map((it) => {
          const run = running[it.id]
          const on = !skipped.has(it.id)
          const team = doc.teams.find((t) => t.id === it.team)
          const pic = it.model_url ?? it.concept_url
          return (
            <div key={it.id} className={cn('overflow-hidden rounded-md border text-[11px]', !on && 'opacity-45')}>
              <div className="relative aspect-square bg-muted/40">
                {pic && <img src={pic} alt={it.title} className="size-full object-contain" />}
                {run && <span className="absolute inset-0 flex items-center justify-center gap-1 bg-background/70"><Loader2 className="size-3.5 animate-spin" />{run.step === 'model' ? tr('3D model') : tr('picture')}</span>}
                <button type="button" role="checkbox" aria-checked={on} aria-label={tr('Include {title}', { title: it.title })}
                  className={cn('absolute top-1 left-1 flex size-4 items-center justify-center rounded border bg-background/80', on && 'border-primary bg-primary text-primary-foreground')}
                  onClick={() => setSkipped((s) => { const n = new Set(s); if (n.has(it.id)) n.delete(it.id); else n.add(it.id); return n })}>
                  {on && <Check className="size-3" />}
                </button>
                {it.concept_ref && !run && (
                  <Button size="icon-xs" variant="secondary" className="absolute top-1 right-1" title={tr('Another picture')} aria-label={tr('Another picture')} onClick={() => void concepts([it])}><RefreshCw /></Button>
                )}
                {it.model_ref && <span className="absolute right-1 bottom-1 rounded bg-emerald-600/90 px-1 text-[10px] text-white">3D</span>}
              </div>
              <p className="flex items-center gap-1 truncate px-1.5 py-1">
                {team && <span className="size-2 shrink-0 rounded-full" style={{ background: team.color }} />}
                <span className="truncate" title={it.title}>{it.title}</span>
                <span className="ml-auto text-muted-foreground">×{it.count}</span>
              </p>
            </div>
          )
        })}
      </div>
      {toDraw.length > 0 && <Button size="sm" variant="outline" className="w-full" onClick={() => void concepts(toDraw)}><ImagePlus />{' '}{tr('Make the pictures ({count})', { count: toDraw.length })}</Button>}
      {toBuild.length > 0 && <Button size="sm" className="w-full" onClick={() => void models(toBuild)}><Box />{' '}{tr('Make the 3D models of the ticked ones ({count})', { count: toBuild.length })}</Button>}
      {ready.length > 0 && <Button size="sm" variant="outline" className="w-full" onClick={useReady}><Check />{' '}{tr('Use the finished models ({count})', { count: ready.length })}</Button>}
    </div>
  )
}
