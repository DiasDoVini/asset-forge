// Meshy / Tripo pipelines: whose account does the work, that provider's options and what the request will cost.
import { useEffect, useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { Cloud, X } from "lucide-react"
import { Link } from "react-router"

import { api, type JsonSchema } from "@/core/api"
import { AssetPicker } from "@/core/components/AssetPicker"
import type { FieldCtx } from "@/core/SchemaForm"
import { SchemaForm } from "@/core/SchemaForm"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { cn } from "@/lib/utils"
import { tr } from "@/core/i18n"

import { blockSchema } from "./GeneratorField"

type Ctx = FieldCtx & { project: string; values?: Record<string, unknown>; setField?: (name: string, v: unknown) => void; root?: JsonSchema }

const CLIPS: Record<string, string> = {
  idle: tr("Idle"), walk: tr("Walk"), run: tr("Run"), dive: tr("Dive"), climb: tr("Climb"), jump: tr("Jump"),
  slash: tr("Slash"), shoot: tr("Shoot"), hurt: tr("Hurt"), fall: tr("Fall"), turn: tr("Turn"),
}
const DEFAULT_CLIPS = ["idle", "walk", "run"]

/** Which pipeline this form belongs to, told by the fields only it has. */
function pipelineOf(root: JsonSchema | undefined): string {
  const p = root?.properties ?? {}
  if (p.tripo_clips) return "3d.cloud_rig"
  if (p.keep_uv) return "3d.cloud_texture"
  if (p.side_views) return "3d.cloud_image_to_3d"
  return p.prompt ? "3d.cloud_text_to_3d" : "3d.cloud_remesh"
}

export function CloudField({ value, set, project, values = {}, setField, root }: Ctx) {
  const services = useQuery({ queryKey: ["cloud3d"], queryFn: api.cloud3d, staleTime: 60_000 })
  const provider = (value as "meshy" | "tripo" | undefined) ?? "meshy"
  const service = services.data?.find((s) => s.id === provider)
  const props = root?.properties ?? {}
  const block = props[provider] ? blockSchema(root, provider) : undefined
  const pipeline = pipelineOf(root)
  // the price does not depend on the prompt: a placeholder keeps the request valid while it is empty
  const params = { ...values, provider, ...(props.prompt && !values.prompt && !values.image ? { prompt: "x" } : {}) }
  const cost = useQuery({
    queryKey: ["cloud3d-estimate", pipeline, params],
    queryFn: () => api.cloud3dEstimate(pipeline, params),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  const balance = service?.balance
  const short = cost.data?.credits != null && balance != null && cost.data.credits > balance

  return (
    <div className="grid gap-3 rounded-lg border p-3">
      <Label className="flex items-center gap-1.5"><Cloud className="size-4" /> {tr("Cloud service (paid)")}</Label>
      <div className="grid grid-cols-2 gap-1 rounded-md bg-muted p-1" role="group" aria-label={tr("Cloud service (paid)")}>
        {(["meshy", "tripo"] as const).map((id) => (
          <button key={id} type="button" aria-pressed={provider === id} onClick={() => set(id === "meshy" ? undefined : id)}
            className={cn("rounded px-2 py-1.5 text-xs font-medium transition-colors",
              provider === id ? "bg-background shadow-sm" : "text-muted-foreground hover:text-foreground")}>
            {id === "meshy" ? "Meshy" : "Tripo"}
          </button>
        ))}
      </div>

      {service && !service.available && (
        <p role="alert" className="rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-xs">
          {tr("No {service} key yet.", { service: service.title })}{" "}
          <Link to="/options?tab=cloud" className="underline underline-offset-2">{tr("Paste yours in Settings")}</Link>
        </p>
      )}
      {service?.error && <p role="alert" className="text-xs text-destructive">{service.error}</p>}
      <p className="text-xs text-muted-foreground" aria-live="polite">
        {cost.data?.error
          ? <span className="text-destructive">{cost.data.error}</span>
          : cost.data?.credits != null && <b className="font-medium text-foreground">{tr("About {n} credits", { n: cost.data.credits })}</b>}
        {balance != null && <> · {tr("your balance: {n}", { n: balance })}</>}
        {short && <span className="text-destructive"> · {tr("not enough credits")}</span>}
        <br />{tr("Your prompt, images or model are sent to the service. 18+ projects are never sent.")}
      </p>

      {props.image && (
        <div className="grid gap-1.5">
          <Label>{tr("Reference image")} <span className="text-xs font-normal text-muted-foreground">{tr("instead of a description")}</span></Label>
          <AssetPicker project={project} value={values.image as string | undefined} onChange={(v) => setField?.("image", v)} placeholder={tr("no image")} />
        </div>
      )}
      {props.tripo_clips && provider === "tripo" && <TripoClips values={values} setField={setField} />}
      {props.meshy_actions && provider === "meshy" && <MeshyActions values={values} setField={setField} enabled={Boolean(service?.available)} />}

      {block && (
        <div className="border-t pt-3">
          <SchemaForm schema={block} value={(values[provider] as Record<string, unknown> | undefined) ?? {}}
            onChange={(v) => setField?.(provider, Object.keys(v).length ? v : undefined)} />
        </div>
      )}
    </div>
  )
}

type Part = { values: Record<string, unknown>; setField?: (name: string, v: unknown) => void }

function TripoClips({ values, setField }: Part) {
  const biped = ((values.body as string | undefined) ?? "biped") === "biped"
  const chosen = (values.tripo_clips as string[] | undefined) ?? DEFAULT_CLIPS
  if (!biped) return <p className="text-xs text-muted-foreground">{tr("Creatures come with their walk cycle (birds with the skeleton only).")}</p>
  return (
    <div className="grid gap-1.5">
      <Label>{tr("Animations")} <span className="text-xs font-normal text-muted-foreground">{tr("10 credits each")}</span></Label>
      <div className="flex flex-wrap gap-1">
        {Object.entries(CLIPS).map(([id, title]) => {
          const on = chosen.includes(id)
          return (
            <Button key={id} type="button" size="sm" variant={on ? "secondary" : "outline"} aria-pressed={on}
              onClick={() => setField?.("tripo_clips", on ? chosen.filter((c) => c !== id) : [...chosen, id])}>
              {title}
            </Button>
          )
        })}
      </div>
    </div>
  )
}

function MeshyActions({ values, setField, enabled }: Part & { enabled: boolean }) {
  const [text, setText] = useState("")
  const [search, setSearch] = useState("")
  const [names, setNames] = useState<Record<number, string>>({})
  useEffect(() => {
    const t = setTimeout(() => setSearch(text.trim()), 400)
    return () => clearTimeout(t)
  }, [text])
  const found = useQuery({ queryKey: ["meshy-animations", search], queryFn: () => api.meshyAnimations(search), enabled: enabled && search.length > 1, staleTime: Infinity })
  const chosen = (values.meshy_actions as number[] | undefined) ?? []
  const change = (ids: number[]) => setField?.("meshy_actions", ids.length ? ids : undefined)
  const rig = (values.body as string | undefined) ?? "biped"
  const options = (found.data ?? []).filter((a) => !chosen.includes(a.action_id) && (!a.rig_type || a.rig_type === rig)).slice(0, 24)
  return (
    <div className="grid gap-1.5">
      <Label htmlFor="meshy-search">{tr("Extra animations")} <span className="text-xs font-normal text-muted-foreground">{tr("up to 10, 3 credits each; a biped already gets walking and running")}</span></Label>
      {chosen.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {chosen.map((id) => (
            <Button key={id} type="button" size="sm" variant="secondary" title={tr("Remove")} onClick={() => change(chosen.filter((c) => c !== id))}>
              {names[id] ?? id} <X />
            </Button>
          ))}
        </div>
      )}
      <Input id="meshy-search" value={text} disabled={!enabled} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault() }}
        placeholder={enabled ? tr("Search the Meshy library: attack, dance…") : tr("Needs the Meshy key")} />
      {found.error && <p className="text-xs text-destructive">{String(found.error instanceof Error ? found.error.message : found.error)}</p>}
      {options.length > 0 && chosen.length < 10 && (
        <div className="flex max-h-40 flex-wrap gap-1 overflow-y-auto">
          {options.map((a) => (
            <Button key={a.action_id} type="button" size="sm" variant="outline"
              onClick={() => { setNames((n) => ({ ...n, [a.action_id]: a.name })); change([...chosen, a.action_id]) }}>
              {a.name}
            </Button>
          ))}
        </div>
      )}
      {found.data && !options.length && <p className="text-xs text-muted-foreground">{tr("Nothing found")}</p>}
    </div>
  )
}
