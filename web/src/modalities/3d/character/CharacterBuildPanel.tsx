// "Character by parts": guided build of a character from its concept. One card per step with its picture; approve it or
// ask for another one, then go on. The server keeps the state (GET /api/projects/:slug/characters/:name).
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, CheckCircle2, CircleDashed, Loader2, Play, Plus, RotateCcw, Trash2, TriangleAlert } from "lucide-react"
import { useEffect, useState, type ReactNode } from "react"
import { Link } from "react-router"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"
import { api } from "@/core/api"
import { tr } from "@/core/i18n"
import type { PanelProps } from "@/core/registry"
import { cn } from "@/lib/utils"

import { runJob, splitRef } from "../editor/jobs"
import { EMPTY_ITEM, itemParams, rowsOf, stepParts, verdicts, type BuildStep, type CharacterBuild, type ItemRow } from "./build"

const SLOTS: [string, string][] = [
  ["hand_r", tr("Right hand")], ["hand_l", tr("Left hand")], ["head_top", tr("On the head")], ["face", tr("Face")],
  ["neck", tr("Neck")], ["shoulders", tr("Shoulders")], ["back", tr("Back")], ["waist", tr("Waist")], ["skirt", tr("Skirt")],
  ["hip_l", tr("Left hip")], ["hip_r", tr("Right hip")], ["floating", tr("Floating")],
]
const STAGES = [tr("Concept"), tr("References"), tr("3D parts"), tr("Assembly"), tr("Rig, animations and game files")]
const KINDS: Record<string, string> = {
  concept: tr("Concept"), head_ref: tr("Head reference"), body_ref: tr("Body reference"), item_ref: tr("Reference"),
  head_3d: tr("Head in 3D"), body_3d: tr("Body in 3D"), item_3d: tr("3D model"), assembly: tr("Assembled character"), finish: tr("Finished character"),
}

function stepTitle(id: string): string {
  const { kind, item } = stepParts(id)
  return item ? `${KINDS[kind] ?? kind}: ${item}` : (KINDS[kind] ?? kind)
}

export function CharacterBuildPanel({ asset, project }: PanelProps) {
  const qc = useQueryClient()
  const known = (asset.extra?.character_build as { name?: string } | undefined)?.name
  const builds = useQuery({ queryKey: ["characters", project.slug], queryFn: () => api.characterBuilds(project.slug), refetchInterval: 8000 })
  const fromConcept = builds.data?.filter((b) => b.concept?.split("@")[0] === asset.slug) ?? []
  const [chosen, setChosen] = useState<string | null>(null)
  const build = builds.data?.find((b) => b.name === (known ?? chosen ?? fromConcept[0]?.name)) ?? null

  const [name, setName] = useState("")
  const [items, setItems] = useState<ItemRow[]>([])
  const [cape, setCape] = useState(false)
  const [capeColor, setCapeColor] = useState("#8a1f2b")
  const [trimColor, setTrimColor] = useState("#c9a24b")
  const [height, setHeight] = useState("")
  const [quality, setQuality] = useState("high")
  const [combat, setCombat] = useState(false)
  const [marks, setMarks] = useState<Record<string, "approve" | "redo" | undefined>>({})
  const [busy, setBusy] = useState<string | null>(null)

  // the form shows what the build was asked for
  const loaded = build?.name
  useEffect(() => {
    if (!build) return
    const s = build.spec as { items?: unknown; cape?: { color?: string; trim?: string | null } | null; height?: number | null; quality?: string; animations?: { sets?: string[] } }
    setItems(rowsOf(s.items))
    setCape(!!s.cape)
    if (s.cape?.color) setCapeColor(s.cape.color)
    if (s.cape?.trim) setTrimColor(s.cape.trim)
    setHeight(s.height ? String(s.height) : "")
    setQuality(s.quality ?? "high")
    setCombat(s.animations?.sets?.includes("combat") ?? false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded])

  const run = async (mode: "review" | "one_shot") => {
    const target = build?.name ?? (name.trim() || `${asset.slug}-character`)
    const { approve, redo } = verdicts(marks)
    const params: Record<string, unknown> = {
      ...(build ? {} : { input_asset: asset.ref }), mode, quality, items: itemParams(items),
      cape: cape ? { color: capeColor, trim: trimColor } : null,
      ...(Number(height) > 0 ? { height: Number(height) } : {}), animations: { sets: combat ? ["basic", "combat"] : ["basic"] },
      approve: mode === "one_shot" ? ["all"] : approve, redo,
    }
    setBusy(tr("Preparing…"))
    setMarks({})
    const poll = window.setInterval(() => void qc.invalidateQueries({ queryKey: ["characters", project.slug] }), 5000)
    try {
      const ref = await runJob(project.slug, "3d.character_parts", params,
        (job) => setBusy(`${job.message ?? ""} ${Math.round((job.progress ?? 0) * 100)}%`), { asset: target })
      setChosen(splitRef(ref).slug)
      await qc.invalidateQueries({ queryKey: ["assets", project.slug] })
    } catch (e) {
      toast.error(String(e).replace(/^Error: /, ""), { duration: 15000 })
    } finally {
      window.clearInterval(poll)
      await qc.invalidateQueries({ queryKey: ["characters", project.slug] })
      setBusy(null)
    }
  }

  // while a run is working the verdict goes straight to it: approved parts continue in the same run
  const judge = async (target: string, id: string, v: "approve" | "redo") => {
    try {
      await api.reviewCharacter(project.slug, target, { [v]: [id] })
      await qc.invalidateQueries({ queryKey: ["characters", project.slug] })
    } catch (e) {
      toast.error(String(e).replace(/^Error: /, ""))
    }
  }

  const judged = Object.values(marks).some(Boolean)
  const canGo = !busy && (!build || judged || build.runnable.length > 0)

  return (
    <div className="flex h-full min-h-[560px] w-full gap-3">
      <div className="min-w-0 flex-1 space-y-5 overflow-y-auto rounded-lg bg-muted/30 p-4">
        {build ? (
          <Stages build={build} project={project.slug} marks={marks}
            onMark={(id, v) => (busy ? void judge(build.name, id, v) : setMarks((m) => ({ ...m, [id]: m[id] === v ? undefined : v })))} />
        ) : (
          <div className="max-w-2xl space-y-3 text-sm">
            <h3 className="text-base font-semibold">{tr("From this picture to a game character, part by part")}</h3>
            <p className="text-muted-foreground">{tr("The head and the body are generated separately, so the face gets all the detail of a model of its own. Then come the props, the assembly, the skeleton with fingers and cloth bones, the animations and the game files.")}</p>
            <ol className="list-decimal space-y-1 pl-5 text-muted-foreground">
              {STAGES.slice(1).map((s) => <li key={s}>{s}</li>)}
            </ol>
            <p className="text-muted-foreground">{tr("You look at every stage: approve what is good, redo only what is not. Clothes that hug the body stay on it; list on the right only what is held, floats, swings or sits on top.")}</p>
          </div>
        )}
      </div>

      <aside className="w-80 shrink-0 space-y-4 overflow-y-auto pr-1 text-sm">
        {!build && (
          <Row label={tr("Name")}>
            <Input className="h-7 text-xs" value={name} placeholder={`${asset.slug}-character`} onChange={(e) => setName(e.target.value)} aria-label={tr("Name")} />
          </Row>
        )}
        {!known && fromConcept.length > 1 && (
          <NativeSelect size="sm" value={build?.name ?? ""} onChange={(e) => setChosen(e.target.value)} aria-label={tr("Character build")}>
            {fromConcept.map((b) => <option key={b.name} value={b.name}>{b.name}</option>)}
          </NativeSelect>
        )}
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-semibold">{tr("Wearables and props")}</h4>
            <Button size="sm" variant="ghost" onClick={() => setItems((r) => [...r, EMPTY_ITEM])}><Plus className="size-3.5" />{tr("Add")}</Button>
          </div>
          {items.map((row, i) => (
            <ItemForm key={i} row={row} onChange={(r) => setItems((all) => all.map((x, k) => (k === i ? r : x)))}
              onRemove={() => setItems((all) => all.filter((_, k) => k !== i))} />
          ))}
        </section>
        <section className="space-y-2">
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={cape} onChange={(e) => setCape(e.target.checked)} />{tr("Cape cut to the body and simulated")}
          </label>
          {cape && (
            <div className="flex gap-4 text-xs">
              <label className="flex items-center gap-2">{tr("Color")}<input type="color" value={capeColor} onChange={(e) => setCapeColor(e.target.value)} /></label>
              <label className="flex items-center gap-2">{tr("Border")}<input type="color" value={trimColor} onChange={(e) => setTrimColor(e.target.value)} /></label>
            </div>
          )}
        </section>
        <section className="space-y-2">
          <Row label={tr("Height (m)")}>
            <Input className="h-7 text-xs" type="number" step="0.05" min="0" value={height} placeholder="1.8" onChange={(e) => setHeight(e.target.value)} aria-label={tr("Height (m)")} />
          </Row>
          <Row label={tr("Quality")}>
            <NativeSelect size="sm" value={quality} onChange={(e) => setQuality(e.target.value)} aria-label={tr("Quality")}>
              <option value="high">{tr("High")}</option>
              <option value="draft">{tr("Draft (fast)")}</option>
            </NativeSelect>
          </Row>
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={combat} onChange={(e) => setCombat(e.target.checked)} />{tr("Combat animations too")}
          </label>
        </section>
        <div className="space-y-2">
          <Button className="w-full" disabled={!canGo} onClick={() => void run("review")}>
            {busy ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4" />}
            {build ? tr("Continue to the next stage") : tr("Start with the references")}
          </Button>
          <Button className="w-full" variant="outline" disabled={!!busy || !!build?.finished} onClick={() => void run("one_shot")}>
            {tr("Do everything to the end")}
          </Button>
          {busy && <p className="text-xs text-muted-foreground" role="status">{busy}</p>}
          {build && !busy && build.waiting.length > 0 && !judged && (
            <p className="text-xs text-muted-foreground">{tr("Approve or redo the parts marked for review to go on.")}</p>
          )}
          {build && !busy && <p className="text-xs text-muted-foreground">{tr("Changes in this form only remake what depends on them.")}</p>}
        </div>
      </aside>
    </div>
  )
}

function Stages({ build, project, marks, onMark }: {
  build: CharacterBuild; project: string; marks: Record<string, "approve" | "redo" | undefined>
  onMark: (id: string, v: "approve" | "redo") => void
}) {
  return (
    <>
      {STAGES.map((title, stage) => {
        const steps = build.steps.filter((s) => s.stage === stage)
        if (!steps.length) return null
        return (
          <section key={title} className="space-y-2">
            <h3 className="text-sm font-semibold">{title}</h3>
            <div className="grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(min(100%,220px),1fr))]">
              {steps.map((s) => <StepCard key={s.id} step={s} project={project} mark={marks[s.id]} onMark={(v) => onMark(s.id, v)} />)}
            </div>
          </section>
        )
      })}
    </>
  )
}

function StepCard({ step, project, mark, onMark }: {
  step: BuildStep; project: string; mark?: "approve" | "redo"; onMark: (v: "approve" | "redo") => void
}) {
  const link = step.asset?.includes("@v") ? splitRef(step.asset) : null
  const title = stepTitle(step.id)
  return (
    <article className={cn("overflow-hidden rounded-lg border bg-background", (step.stage >= 3) && "[grid-column:1/-1]")} aria-label={title}>
      {step.preview_url ? (
        <a href={step.preview_url} target="_blank" rel="noreferrer">
          <img src={step.preview_url} alt={title} className={cn("w-full bg-muted object-contain", step.stage >= 3 ? "max-h-[560px]" : "h-52", step.outdated && "opacity-50")} />
        </a>
      ) : <div className="grid h-24 place-items-center bg-muted text-muted-foreground"><CircleDashed className="size-5" /></div>}
      <div className="space-y-2 p-2">
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-xs font-medium">{title}</span>
          <StatusBadge step={step} />
        </div>
        {step.error && step.status === "failed" && <p className="text-xs text-destructive">{step.error}</p>}
        <div className="flex flex-wrap items-center gap-1">
          {step.status === "review" && !step.todo && (
            <Button size="sm" variant={mark === "approve" ? "default" : "outline"} aria-pressed={mark === "approve"} onClick={() => onMark("approve")}>
              <Check className="size-3.5" />{tr("Approve")}
            </Button>
          )}
          {step.asset && (
            <Button size="sm" variant={mark === "redo" ? "destructive" : "ghost"} aria-pressed={mark === "redo"} onClick={() => onMark("redo")}>
              <RotateCcw className="size-3.5" />{tr("Redo")}
            </Button>
          )}
          {link && <Link className="ml-auto text-xs underline" to={`/p/${project}/a/${link.slug}/${link.version}`}>{tr("Open")}</Link>}
        </div>
      </div>
    </article>
  )
}

function StatusBadge({ step }: { step: BuildStep }) {
  if (step.status === "failed") return <Badge variant="destructive"><TriangleAlert className="size-3" />{tr("Failed")}</Badge>
  if (step.outdated) return <Badge variant="outline">{tr("Out of date")}</Badge>
  if (step.status === "approved") return <Badge variant="secondary"><CheckCircle2 className="size-3" />{tr("Approved")}</Badge>
  if (step.status === "review") return <Badge>{tr("Review")}</Badge>
  return <Badge variant="outline">{tr("To do")}</Badge>
}

function ItemForm({ row, onChange, onRemove }: { row: ItemRow; onChange: (r: ItemRow) => void; onRemove: () => void }) {
  const set = (k: keyof ItemRow) => (e: { target: { value: string } }) => onChange({ ...row, [k]: e.target.value })
  return (
    <div className="space-y-1.5 rounded-md border p-2">
      <div className="flex gap-1">
        <Input className="h-7 text-xs" placeholder={tr("e.g. sword")} value={row.name} onChange={set("name")} aria-label={tr("Item name")} />
        <Button size="icon" variant="ghost" className="size-7 shrink-0" onClick={onRemove} aria-label={tr("Remove item")}><Trash2 className="size-3.5" /></Button>
      </div>
      <Input className="h-7 text-xs" placeholder={tr("What it looks like (in English works best)")} value={row.description} onChange={set("description")} aria-label={tr("Item description")} />
      <NativeSelect size="sm" className="w-full" value={row.slot} onChange={set("slot")} aria-label={tr("Place on the character")}>
        {SLOTS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </NativeSelect>
      <details className="text-xs">
        <summary className="cursor-pointer text-muted-foreground">{tr("Source and placement")}</summary>
        <div className="mt-1.5 space-y-1.5">
          <Input className="h-7 text-xs" placeholder={tr("Use an existing asset (slug)")} value={row.asset} onChange={set("asset")} aria-label={tr("Use an existing asset (slug)")} />
          <label className="flex items-center gap-2"><input type="checkbox" checked={row.in_concept} onChange={(e) => onChange({ ...row, in_concept: e.target.checked })} />{tr("It appears in the concept")}</label>
          <Row label={tr("Size (m)")}><Input className="h-7 text-xs" value={row.size} placeholder={tr("automatic")} onChange={set("size")} aria-label={tr("Size (m)")} /></Row>
          <Row label={tr("Move x, y, z (m)")}><Input className="h-7 text-xs" value={row.offset} placeholder="0, 0, 0" onChange={set("offset")} aria-label={tr("Move x, y, z (m)")} /></Row>
          <Row label={tr("Turn x, y, z (°)")}><Input className="h-7 text-xs" value={row.rotation} placeholder="0, 0, 0" onChange={set("rotation")} aria-label={tr("Turn x, y, z (°)")} /></Row>
        </div>
      </details>
    </div>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[110px_1fr] items-center gap-2 text-xs">
      <span className="text-muted-foreground">{label}</span>
      {children}
    </div>
  )
}
