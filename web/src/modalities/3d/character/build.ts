// Characters by parts: types and helpers of the guided build (3d.character_parts).

export type StepStatus = "pending" | "review" | "approved" | "failed"

export interface BuildStep {
  id: string
  stage: number
  needs: string[]
  todo: boolean
  outdated: boolean
  ready: boolean
  status: StepStatus
  asset: string | null
  preview_url?: string | null
  error: string | null
  history: string[]
}

export interface CharacterBuild {
  name: string
  concept: string | null
  spec: Record<string, unknown>
  stages: string[]
  steps: BuildStep[]
  waiting: string[]
  runnable: string[]
  finished: boolean
  updated: number
}

export interface ItemRow {
  name: string
  slot: string
  description: string
  asset: string
  in_concept: boolean
  size: string
  offset: string
  rotation: string
}

export const EMPTY_ITEM: ItemRow = { name: "", slot: "hand_r", description: "", asset: "", in_concept: true, size: "", offset: "", rotation: "" }

/** "0, 0.1, -2" -> [0, 0.1, -2]; anything else -> null */
export function vec3(text: string): [number, number, number] | null {
  const n = text.split(/[,;\s]+/).filter(Boolean).map(Number)
  return n.length === 3 && n.every(Number.isFinite) ? (n as [number, number, number]) : null
}

export function itemParams(rows: ItemRow[]): Record<string, unknown>[] {
  return rows.filter((r) => r.name.trim()).map((r) => {
    const placement: Record<string, unknown> = {}
    if (Number(r.size) > 0) placement.size = Number(r.size)
    const offset = vec3(r.offset)
    const rotation = vec3(r.rotation)
    if (offset) placement.offset = offset
    if (rotation) placement.rotation = rotation
    return {
      name: r.name.trim(), slot: r.slot, description: r.description.trim(), in_concept: r.in_concept,
      ...(r.asset.trim() ? { asset: r.asset.trim() } : {}), placement,
    }
  })
}

export function rowsOf(items: unknown): ItemRow[] {
  if (!Array.isArray(items)) return []
  return items.map((raw) => {
    const i = raw as { name?: string; slot?: string; description?: string; asset?: string | null; in_concept?: boolean; placement?: { size?: number | null; offset?: number[]; rotation?: number[] } }
    const three = (v?: number[]) => (v && v.some((n) => n !== 0) ? v.join(", ") : "")
    return {
      name: i.name ?? "", slot: i.slot ?? "hand_r", description: i.description ?? "", asset: i.asset ?? "", in_concept: i.in_concept ?? true,
      size: i.placement?.size ? String(i.placement.size) : "", offset: three(i.placement?.offset), rotation: three(i.placement?.rotation),
    }
  })
}

/** What a run does with the verdicts chosen on the cards. */
export function verdicts(marks: Record<string, "approve" | "redo" | undefined>): { approve: string[]; redo: string[] } {
  const pick = (v: string) => Object.keys(marks).filter((k) => marks[k] === v)
  return { approve: pick("approve"), redo: pick("redo") }
}

/** "item_3d:pointed-hat" -> { kind: "item_3d", item: "pointed hat" } */
export function stepParts(id: string): { kind: string; item: string } {
  const [kind, item = ""] = id.split(":")
  return { kind, item: item.replace(/-/g, " ") }
}
