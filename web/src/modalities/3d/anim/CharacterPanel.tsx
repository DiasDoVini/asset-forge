// "Personagem": turn a character concept (image or 3D model) into an animatable asset (3d.character: T-pose redraw
// without weapons/capes, props apart, 3D again, rig) or rig a mesh as it is (3d.character_rig); on a rigged character,
// add more library animations (3d.retarget) and read the deformation check.
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, Bone, CheckCircle2, Clapperboard, Loader2, Shirt, Sparkles, Swords, Wand2 } from "lucide-react"
import { useMemo, useState, type ReactNode } from "react"
import { Link, useNavigate } from "react-router"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/core/api"
import type { PanelProps } from "@/core/registry"
import { cn } from "@/lib/utils"

import { runJob, splitRef } from "../editor/jobs"
import { tr } from '@/core/i18n'

type Mode = "ai" | "rig" | "retarget"

const SETS: [string, string, string][] = [
  ["basic", tr('Basic'), tr('idle, walk, run, jump, crouch, roll, hurt, death')],
  ["combat", tr('Combat'), tr('sword, punches, magic, pistol, shield')],
  ["social", "Social", tr('talk, dance, sit, yes/no')],
  ["all", tr('All clips'), tr('all clips in the library')],
]

// same default as forge_3d.character.DEFAULT_REMOVE (the image editor reads English best)
const DEFAULT_REMOVE = "weapons, shields, staffs and anything held in the hands, capes and cloaks, and objects floating around the character"

interface CharacterInfo {
  skeleton?: string
  joints?: number
  height?: number
  library?: string | null
  base?: string
  props?: { item: string; asset: string }[]
  deformation?: { grade: string; worst_ratio: number; problems: { name: string; torn_pct: number; max_stretch: number; bones: Record<string, number> }[] }
}

export function CharacterPanel({ asset, project }: PanelProps) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const lib = useQuery({ queryKey: ["animation-library"], queryFn: api.animationLibrary, staleTime: 60_000 })
  const anim = asset.extra?.animation as { type?: string; clips?: { name: string }[] } | undefined
  const rigged = asset.kind === "animation" && anim?.type === "skeleton"
  const isImage = asset.modality === "2d"
  const info = (asset.extra?.character ?? null) as CharacterInfo | null
  const modes: Mode[] = rigged ? ["retarget", "rig"] : isImage ? ["ai"] : ["ai", "rig"]
  const [mode, setMode] = useState<Mode>(modes[0])

  const [remove, setRemove] = useState(DEFAULT_REMOVE)
  const [loose, setLoose] = useState("fit")
  const [extract, setExtract] = useState("")
  const [notes, setNotes] = useState("")
  const [generator, setGenerator] = useState("")
  const [texture, setTexture] = useState(true)
  const [sets, setSets] = useState<string[]>(rigged ? [] : ["basic"])
  const [names, setNames] = useState<string[]>([])
  const [rootMotion, setRootMotion] = useState(false)
  const [naming, setNaming] = useState("unreal")
  const [fingers, setFingers] = useState(false)
  const [meshFix, setMeshFix] = useState("clean")
  const [binding, setBinding] = useState("surface")
  const [height, setHeight] = useState("")
  const [replace, setReplace] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)

  const files = asset.files
  const img = (name: string) => files.find((f) => f.path === name || f.path.endsWith(`/${name}`))
  const have = new Set(anim?.clips?.map((c) => c.name) ?? [])

  const animations = { sets, names, root_motion: rootMotion }
  const rig = {
    naming, fingers, mesh_fix: meshFix, binding, ...(height ? { height: Number(height) } : {}),
  }

  const submit = async () => {
    let pipeline = "3d.character_rig"
    let params: Record<string, unknown> = { input_asset: asset.ref, animations, rig }
    let opts: { asset?: string } = rigged ? { asset: asset.slug } : {}
    let label = tr('Rigging the character…')
    if (mode === "ai") {
      pipeline = "3d.character"
      label = tr('Preparing the character… (T-pose, 3D and rig: a few minutes)')
      params = {
        ...params, remove, loose_clothing: loose, notes: notes || null, texture,
        extract: extract.split(",").map((s) => s.trim()).filter(Boolean),
        ...(generator ? { generator } : {}),
      }
      opts = {}
    } else if (mode === "retarget") {
      pipeline = "3d.retarget"
      label = tr('Applying the animations…')
      params = { input_asset: asset.ref, animations, replace }
      opts = {}
    }
    setBusy(label)
    try {
      const ref = await runJob(project.slug, pipeline, params,
        (job) => setBusy(`${job.message ?? label} ${Math.round((job.progress ?? 0) * 100)}%`), opts)
      toast.success(tr('Done: {ref}', { ref }))
      const { slug, version } = splitRef(ref)
      await qc.invalidateQueries({ queryKey: ["versions", project.slug, slug] })
      await qc.invalidateQueries({ queryKey: ["assets", project.slug] })
      nav(`/p/${project.slug}/a/${slug}/${version}`)
    } catch (e) {
      toast.error(String(e).replace(/^Error: /, ""), { duration: 15000 })
    } finally {
      setBusy(null)
    }
  }

  const noLibrary = lib.data && lib.data.files.length === 0
  const nothingToAdd = mode === "retarget" && !sets.length && !names.length

  return (
    <div className="flex h-full min-h-[560px] w-full gap-3">
      <div className="min-w-0 flex-1 space-y-4 overflow-y-auto rounded-lg bg-muted/30 p-4">
        {info ? (
          <CharacterResult info={info} slug={project.slug} poses={img("poses.png")?.url} tpose={img("tpose.png")?.url}
            stripped={img("stripped.png")?.url} concept={img("concept.png")?.url}
            propImages={files.filter((f) => /prop_[^/]+\.png$/.test(f.path))} />
        ) : rigged ? (
          <p className="text-sm text-muted-foreground">{tr('Rigged character. Add library animations alongside; they are retargeted to its proportions. Edit the joints in the “Skeleton” tab and create your own clips in “Animate”.')}</p>
        ) : (
          <HowItWorks />
        )}
      </div>

      <aside className="w-80 shrink-0 space-y-4 overflow-y-auto pr-1 text-sm">
        {modes.length > 1 && (
          <div className="grid grid-cols-2 gap-1 rounded-md bg-muted p-1">
            {modes.map((m) => (
              <button key={m} type="button" onClick={() => setMode(m)}
                className={cn("rounded px-2 py-1 text-xs font-medium", mode === m ? "bg-background shadow-sm" : "text-muted-foreground")}>
                {m === "ai" ? tr('Regenerate in T-pose (AI)') : m === "rig" ? (rigged ? tr('Redo the rig') : tr('Rig as is')) : tr('Add animations')}
              </button>
            ))}
          </div>
        )}
        <p className="text-xs text-muted-foreground">
          {mode === "ai" && tr('The AI redraws the character in a T-pose without weapons and capes, generates the removed items as separate props, regenerates the 3D and builds the skeleton with animations.')}
          {mode === "rig" && tr('Uses the mesh as is (standing, facing front, in T or A pose): cleans it, fits the skeleton, computes the weights and applies the animations.')}
          {mode === "retarget" && tr('Applies library clips to this character, adjusted to its proportions. Current clips are kept.')}
        </p>

        {mode === "ai" && (
          <Section title={tr('What to remove')} icon={<Swords className="size-3.5" />}>
            <Textarea rows={3} value={remove} onChange={(e) => setRemove(e.target.value)} aria-label={tr('What to remove from the character')} className="text-xs" />
            <Labeled label={tr('Loose clothing')}>
              <NativeSelect size="sm" value={loose} onChange={(e) => setLoose(e.target.value)} aria-label={tr('Loose clothing')}>
                <option value="fit">{tr('Fit to body')}</option>
                <option value="keep">{tr('Keep as is')}</option>
                <option value="remove">{tr('Remove (show what is underneath)')}</option>
              </NativeSelect>
            </Labeled>
            <Labeled label={tr('Separate props')}>
              <Input className="h-7 text-xs" placeholder={tr('e.g. staff, shield')} value={extract} onChange={(e) => setExtract(e.target.value)} aria-label={tr('Items generated as separate props')} />
            </Labeled>
            <Labeled label={tr('Notes')}>
              <Input className="h-7 text-xs" placeholder={tr('e.g. keep the hat')} value={notes} onChange={(e) => setNotes(e.target.value)} aria-label={tr('Notes for the AI')} />
            </Labeled>
            <Labeled label={tr('3D method')}>
              <NativeSelect size="sm" value={generator} onChange={(e) => setGenerator(e.target.value)} aria-label={tr('3D method')}>
                <option value="">{tr('Automatic')}</option>
                <option value="trellis2">{tr('TRELLIS.2')}</option>
                <option value="hunyuan3d-2.1">{tr('Hunyuan3D 2.1')}</option>
              </NativeSelect>
            </Labeled>
            <Check checked={texture} onChange={setTexture}>{tr('Texture (TRELLIS.2)')}</Check>
          </Section>
        )}

        <Section title={tr('Animations')} icon={<Clapperboard className="size-3.5" />}>
          {lib.isLoading && <p className="text-xs text-muted-foreground"><Loader2 className="mr-1 inline size-3 animate-spin" />{tr('Reading the library…')}</p>}
          {noLibrary && (
            <p className="rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-xs">
              {tr('No animation library found. Set the folder in')}{' '}<Link className="underline" to="/options?tab=anim">{tr('Settings › 3D animations')}</Link>.
            </p>
          )}
          <div className="grid grid-cols-2 gap-1">
            {SETS.map(([id, label, hint]) => (
              <Check key={id} checked={sets.includes(id)} title={hint}
                onChange={(on) => setSets((s) => (on ? [...s.filter((x) => x !== id), id] : s.filter((x) => x !== id)))}>{label}</Check>
            ))}
          </div>
          {lib.data && lib.data.files.length > 0 && (
            <ClipPicker files={lib.data.files.filter((f) => !f.root_motion)} picked={names} have={have}
              inSets={new Set(sets.flatMap((s) => (s === "all" ? [] : lib.data!.sets[s] ?? [])))} onChange={setNames} />
          )}
          <Check checked={rootMotion} onChange={setRootMotion}>{tr('With displacement (root motion)')}</Check>
          {mode === "retarget" && <Check checked={replace} onChange={setReplace}>{tr('Replace the current clips')}</Check>}
        </Section>

        {mode !== "retarget" && (
          <Section title={tr('Skeleton and mesh')} icon={<Bone className="size-3.5" />}>
            <Labeled label={tr('Names')}>
              <NativeSelect size="sm" value={naming} onChange={(e) => setNaming(e.target.value)} aria-label={tr('Bone names')}>
                <option value="unreal">{tr('Unreal / UAL')}</option>
                <option value="mixamo">{tr('Mixamo / Unity')}</option>
              </NativeSelect>
            </Labeled>
            <Labeled label={tr('Mesh')}>
              <NativeSelect size="sm" value={meshFix} onChange={(e) => setMeshFix(e.target.value)} aria-label={tr('Mesh fix')}>
                <option value="clean">{tr('Clean (keeps the texture)')}</option>
                <option value="rebuild">{tr('Rebuild as a closed surface')}</option>
                <option value="none">{tr('Use as is')}</option>
              </NativeSelect>
            </Labeled>
            <Labeled label={tr('Weights')}>
              <NativeSelect size="sm" value={binding} onChange={(e) => setBinding(e.target.value)} aria-label={tr('Weight calculation')}>
                <option value="surface">{tr('Surface (bodies)')}</option>
                <option value="volume">{tr('Volume (long hair, skirts)')}</option>
              </NativeSelect>
            </Labeled>
            <Labeled label={tr('Height')}>
              <Input className="h-7 text-xs" inputMode="decimal" placeholder={tr('project default or 1.8')} value={height}
                onChange={(e) => setHeight(e.target.value.replace(/[^\d.]/g, ""))} aria-label={tr('Height')} />
            </Labeled>
            <Check checked={fingers} onChange={setFingers}>{tr('Finger bones (hands with separate fingers)')}</Check>
          </Section>
        )}

        <Button className="w-full" disabled={!!busy || nothingToAdd || (noLibrary && (sets.length > 0 || names.length > 0))} onClick={submit}>
          {busy ? <Loader2 className="animate-spin" /> : mode === "ai" ? <Sparkles /> : <Wand2 />}
          {mode === "ai" ? tr('Prepare character') : mode === "rig" ? tr('Rig and animate') : tr('Add animations')}
        </Button>
        {busy && <p className="text-xs text-muted-foreground">{busy}</p>}
      </aside>
    </div>
  )
}

function ClipPicker({ files, picked, have, inSets, onChange }: {
  files: { id: string; clips: { name: string; duration: number }[] }[]
  picked: string[]; have: Set<string>; inSets: Set<string>; onChange: (v: string[]) => void
}) {
  const [q, setQ] = useState("")
  const [open, setOpen] = useState(false)
  const all = useMemo(() => {
    const seen = new Set<string>()
    return files.flatMap((f) => f.clips.filter((c) => c.name !== "A_TPose" && !seen.has(c.name) && (seen.add(c.name), true)).map((c) => ({ ...c, lib: f.id })))
  }, [files])
  const shown = all.filter((c) => !q || c.name.toLowerCase().includes(q.toLowerCase()))
  return (
    <div className="rounded-md border">
      <button type="button" className="flex w-full items-center justify-between px-2 py-1.5 text-xs" onClick={() => setOpen((o) => !o)}>
        <span>{tr('Choose clips')}{' '}{picked.length > 0 && <Badge variant="secondary" className="ml-1">{picked.length}</Badge>}</span>
        <span className="text-muted-foreground">{tr('{count} in the library {open}', { count: all.length, open: open ? "▴" : "▾" })}</span>
      </button>
      {open && (
        <div className="space-y-1 border-t p-2">
          <Input className="h-7 text-xs" placeholder={tr('Search (walk, sword, idle…)')} value={q} onChange={(e) => setQ(e.target.value)} aria-label={tr('Search clips')} />
          <ul className="max-h-56 space-y-0.5 overflow-y-auto">
            {shown.map((c) => {
              const on = picked.includes(c.name)
              const implied = inSets.has(c.name)
              return (
                <li key={c.name}>
                  <label className={cn("flex items-center gap-2 rounded px-1 py-0.5 text-xs hover:bg-accent/50", implied && "text-muted-foreground")}>
                    <input type="checkbox" checked={on || implied} disabled={implied}
                      onChange={(e) => onChange(e.target.checked ? [...picked, c.name] : picked.filter((n) => n !== c.name))} />
                    <span className="truncate font-mono">{c.name}</span>
                    {have.has(c.name) && <Badge variant="outline" className="text-[10px]">{tr('already has')}</Badge>}
                    <span className="ml-auto shrink-0 text-muted-foreground">{c.duration.toFixed(1)}s</span>
                  </label>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}

function CharacterResult({ info, slug, poses, tpose, stripped, concept, propImages }: {
  info: CharacterInfo; slug: string; poses?: string; tpose?: string; stripped?: string; concept?: string
  propImages: { path: string; url: string }[]
}) {
  const d = info.deformation
  const linkOf = (ref: string) => {
    const { slug: s, version } = splitRef(ref)
    return `/p/${slug}/a/${s}/${version}`
  }
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge variant="secondary">{info.skeleton}</Badge>
        <span className="text-muted-foreground">{info.joints}{' '}{tr('bones ·')}{' '}{info.height}{' '}{tr('tall{value}', { value: info.library ? tr(' · {library} library', { library: info.library }) : "" })}</span>
        {d && (
          <span className={cn("flex items-center gap-1", d.grade === "ok" ? "text-emerald-600" : d.grade === "warn" ? "text-amber-600" : "text-red-600")}>
            {d.grade === "ok" ? <CheckCircle2 className="size-3.5" /> : <AlertTriangle className="size-3.5" />}
            {tr('deformation: {grade}', { grade: d.grade === "ok" ? tr('no tears') : d.grade === "warn" ? tr('small tears') : tr('visible tears') })}
          </span>
        )}
      </div>
      {d && d.problems.length > 0 && (
        <details className="rounded-md border bg-background p-2 text-xs">
          <summary className="cursor-pointer">{tr('Where it stretches ({count} clip(s))', { count: d.problems.length })}</summary>
          <ul className="mt-1 space-y-0.5">
            {d.problems.map((p) => (
              <li key={p.name}><span className="font-mono">{p.name}</span>{tr(': {torn_pct}% of edges (up to x{max_stretch}) near {keys}', { torn_pct: p.torn_pct, max_stretch: p.max_stretch, keys: Object.keys(p.bones).join(", ") })}</li>
            ))}
          </ul>
          <p className="mt-1 text-muted-foreground">{tr('Adjust the joints in the “Skeleton” tab, use “Weights: volume” for hair/skirts or “Mesh: rebuild as a closed surface”.')}</p>
        </details>
      )}
      {poses && <Figure title={tr('Poses (animation preview)')} src={poses} />}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        {concept && <Figure title={tr('Concept')} src={concept} small />}
        {stripped && <Figure title={tr('Without the items')} src={stripped} small />}
        {tpose && <Figure title={tr('T-pose (AI)')} src={tpose} small />}
        {propImages.map((f) => <Figure key={f.path} title={f.path.replace(/^.*prop_|\.png$/g, "")} src={f.url} small />)}
      </div>
      {(info.base || info.props?.length) && (
        <div className="flex flex-wrap gap-2 text-xs">
          {info.base && <Button size="sm" variant="outline" render={<Link to={linkOf(info.base)} />}><Shirt />{' '}{tr('T-pose mesh ({base})', { base: info.base })}</Button>}
          {info.props?.map((p) => <Button key={p.asset} size="sm" variant="outline" render={<Link to={linkOf(p.asset)} />}><Swords /> {p.item}</Button>)}
        </div>
      )}
    </>
  )
}

function HowItWorks() {
  const steps: [string, string][] = [
    ["T-pose", tr('The AI redraws the character facing front, arms out, in the pose of the library\'s mannequin.')],
    [tr('Separate'), tr('Weapons, shields, capes and loose objects are removed from the body; the ones you ask for become separate 3D props.')],
    [tr('3D again'), tr('The body is generated again in 3D from the T-pose (TRELLIS.2 or Hunyuan3D), with space under the arms.')],
    [tr('Mesh'), tr('Loose fragments and broken faces are cleaned up; optionally it becomes a single closed surface.')],
    [tr('Skeleton'), tr('Humanoid skeleton (Unreal/UAL or Mixamo names) fitted to the body; smooth weights with no steps between bones.')],
    [tr('Animations'), tr('Universal Animation Library clips retargeted to the character\'s proportions, with a pose preview.')],
    [tr('Check'), tr('Each clip is played and the regions that stretch or tear are pointed out.')],
  ]
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-medium">{tr('From concept to animatable character')}</h3>
      <ol className="space-y-2">
        {steps.map(([t, d], i) => (
          <li key={t} className="flex gap-3 text-sm">
            <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">{i + 1}</span>
            <span><span className="font-medium">{t}.</span> <span className="text-muted-foreground">{d}</span></span>
          </li>
        ))}
      </ol>
      <p className="text-xs text-muted-foreground">{tr('The result is an animation asset (GLB with skeleton and clips) ready for Godot, Unity and Unreal. The T-pose mesh and the props are kept as their own assets.')}</p>
    </div>
  )
}

function Figure({ title, src, small }: { title: string; src: string; small?: boolean }) {
  return (
    <figure className="space-y-1">
      <figcaption className="text-xs text-muted-foreground">{title}</figcaption>
      <a href={src} target="_blank" rel="noreferrer">
        <img src={src} alt={title} className={cn("w-full rounded-md border bg-white object-contain", small ? "aspect-square" : "")} />
      </a>
    </figure>
  )
}

function Check({ checked, onChange, title, children }: { checked: boolean; onChange: (v: boolean) => void; title?: string; children: ReactNode }) {
  return (
    <label className="flex items-center gap-2 text-xs" title={title}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />{children}
    </label>
  )
}

function Labeled({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[5.5rem_1fr] items-center gap-2 text-xs">
      <span className="text-muted-foreground">{label}</span>
      {children}
    </div>
  )
}

function Section({ title, icon, children }: { title: string; icon?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h4 className="flex items-center gap-1.5 text-xs font-medium tracking-wide text-muted-foreground uppercase">{icon}{title}</h4>
      {children}
    </section>
  )
}

export default CharacterPanel
