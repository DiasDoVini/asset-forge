// Generic form built from the JSON schema (pydantic) of a pipeline's params.
// Only sends fields the user changed; the rest uses the server default.
import { useState, type ReactNode } from 'react'
import { ChevronRight } from 'lucide-react'
import type { JsonSchema } from './api'
import { fieldLabel, optionLabel } from './fields'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { Slider } from '@/components/ui/slider'
import { cn } from '@/lib/utils'
import { NativeSelect } from '@/components/ui/native-select'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { tr } from '@/core/i18n'

export type Values = Record<string, unknown>

export type FieldCtx = { name: string; schema: JsonSchema; value: unknown; set: (v: unknown) => void; required: boolean }

export type SchemaFormProps = {
  schema: JsonSchema
  value: Values
  onChange: (v: Values) => void
  hidden?: string[]
  // overrides rendering of specific fields (e.g. asset picker)
  custom?: Record<string, (ctx: FieldCtx) => ReactNode>
  className?: string
  // when given, only these fields show up front; the others go under a collapsed "Advanced settings"
  essential?: Set<string>
}

const LONG_TEXT = new Set(['prompt', 'instruction', 'negative', 'system_prompt', 'notes', 'code'])

function resolve(s: JsonSchema, root: JsonSchema): JsonSchema {
  if (s.$ref) {
    const key = s.$ref.split('/').pop()!
    return resolve(root.$defs?.[key] ?? {}, root)
  }
  return s
}

// anyOf [X, null] -> {X, nullable}
function unwrap(s: JsonSchema, root: JsonSchema): { base: JsonSchema; nullable: boolean } {
  s = resolve(s, root)
  if (s.anyOf) {
    const opts = s.anyOf.map((o) => resolve(o, root))
    const nonNull = opts.filter((o) => o.type !== 'null')
    const nullable = nonNull.length < opts.length
    if (nonNull.length === 1) return { base: { ...nonNull[0], description: s.description, default: s.default, title: s.title }, nullable }
  }
  return { base: s, nullable: false }
}

function typeOf(s: JsonSchema): string {
  if (s.enum) return 'enum'
  const t = Array.isArray(s.type) ? s.type.find((x) => x !== 'null') : s.type
  return t ?? 'string'
}

const HALF = new Set(['width', 'height', 'target_faces'])   // short fields that share a row

export const humanize = fieldLabel

export function SchemaForm({ schema, value, onChange, hidden = [], custom = {}, className, essential }: SchemaFormProps) {
  const props = schema.properties ?? {}
  const required = new Set(schema.required ?? [])
  const names = Object.keys(props).filter((n) => !hidden.includes(n))
  // required fields and long texts first
  names.sort((a, b) => Number(required.has(b)) - Number(required.has(a)) || Number(LONG_TEXT.has(b)) - Number(LONG_TEXT.has(a)))

  const setField = (name: string, v: unknown) => {
    const next = { ...value }
    if (v === undefined || v === '') delete next[name]
    else next[name] = v
    onChange(next)
  }

  const row = (name: string) => {
    const ctx: FieldCtx = { name, schema: props[name], value: value[name], set: (v) => setField(name, v), required: required.has(name) }
    return <div key={name} className={cn('min-w-0 self-end', !(HALF.has(name) && props[name]) && 'sm:col-span-2')}>{custom[name] ? custom[name](ctx) : <Field {...ctx} root={schema} />}</div>
  }
  const up = essential ? names.filter((n) => essential.has(n)) : names
  const advanced = essential ? names.filter((n) => !essential.has(n)) : []
  return (
    <div className={cn('grid grid-cols-1 gap-5 sm:grid-cols-2', className)}>
      {up.map(row)}
      {advanced.length > 0 && (
        <Disclosure className="sm:col-span-2" title={tr('Advanced settings')} hint={changedHint(advanced.filter((n) => value[n] !== undefined).length, advanced.map(humanize))}>
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">{advanced.map(row)}</div>
        </Disclosure>
      )}
    </div>
  )
}

const changedHint = (changed: number, names: string[]) => (changed ? tr('{changed} changed', { changed }) : names.slice(0, 3).join(', ') + (names.length > 3 ? '…' : ''))

/** Collapsed part of a form: the title stays in sight with a hint of what is inside. */
export function Disclosure({ title, hint, children, defaultOpen = false, className }: { className?: string; title: string; hint?: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div className={cn('min-w-0 rounded-xl border bg-foreground/2', className)}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-left text-sm outline-none hover:bg-foreground/4 focus-visible:ring-2 focus-visible:ring-ring">
        <ChevronRight className={cn('size-4 shrink-0 text-muted-foreground transition-transform', open && 'rotate-90')} />
        <span className="shrink-0 font-medium">{title}</span>
        {hint && <span className="min-w-0 truncate text-xs text-muted-foreground">{hint}</span>}
      </button>
      {open && <div className="border-t p-4">{children}</div>}
    </div>
  )
}

/** Descriptions that only repeat the values of the list right below them. */
const listsChoices = (s: JsonSchema) => !!s.enum && s.enum.every((v) => s.description!.includes(String(v))) && s.description!.length < s.enum.join(', ').length + 12

function FieldLabel({ name, schema, required, htmlFor }: { name: string; schema: JsonSchema; required: boolean; htmlFor?: string }) {
  return (
    <div className="mb-1.5">
      <Label htmlFor={htmlFor}>
        {humanize(name)}
        {required && <span className="text-destructive" aria-label={tr('required')}>*</span>}
      </Label>
      {schema.description && !listsChoices(schema) && <p className="mt-0.5 text-xs text-muted-foreground">{schema.description}</p>}
    </div>
  )
}

function Field({ name, schema: raw, value, set, required, root }: FieldCtx & { root: JsonSchema }) {
  const { base, nullable } = unwrap(raw, root)
  const t = typeOf(base)
  const id = `f-${name}`
  const def = base.default ?? raw.default
  const placeholder = def === null || def === undefined ? (nullable ? 'auto' : '') : String(def)

  if (t === 'boolean') {
    if (nullable) {
      const cur = value === undefined ? 'auto' : value ? 'on' : 'off'
      return (
        <div>
          <FieldLabel name={name} schema={base} required={required} />
          <Tabs value={cur} onValueChange={(k) => set(k === 'auto' ? undefined : k === 'on')}>
            <TabsList aria-label={humanize(name)}>
              {(['auto', 'on', 'off'] as const).map((k) => (
                <TabsTrigger key={k} value={k} className="px-3">{k === 'auto' ? 'auto' : k === 'on' ? tr('yes') : tr('no')}</TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
        </div>
      )
    }
    const checked = value === undefined ? Boolean(def) : Boolean(value)
    return (
      <div className="flex items-center justify-between gap-3">
        <FieldLabel name={name} schema={base} required={required} htmlFor={id} />
        <Switch id={id} checked={checked} onCheckedChange={(c) => set(c === Boolean(def) ? undefined : c)} />
      </div>
    )
  }

  if (t === 'enum') {
    const opts = (base.enum ?? []).map(String)
    return (
      <div>
        <FieldLabel name={name} schema={base} required={required} htmlFor={id} />
        <NativeSelect
          id={id}
          wrapperClassName="w-full"
          value={value === undefined ? '' : String(value)}
          onChange={(e) => set(e.target.value === '' ? undefined : e.target.value)}
        >
          <option value="">{def !== undefined && def !== null ? tr('{def} (default)', { def: optionLabel(String(def)) }) : tr('Automatic')}</option>
          {opts.map((o) => (
            <option key={o} value={o}>{optionLabel(o)}</option>
          ))}
        </NativeSelect>
      </div>
    )
  }

  if (t === 'integer' || t === 'number') {
    const min = base.minimum ?? base.exclusiveMinimum
    const max = base.maximum ?? base.exclusiveMaximum
    const step = t === 'integer' ? 1 : (max ?? 10) - (min ?? 0) <= 4 ? 0.05 : 0.5
    const num = value === undefined ? undefined : Number(value)
    const showSlider = min !== undefined && max !== undefined && max - min <= 256
    return (
      <div>
        <FieldLabel name={name} schema={base} required={required} htmlFor={id} />
        <div className="flex items-center gap-3">
          {showSlider && (
            <Slider
              className="flex-1"
              min={min}
              max={max}
              step={step}
              value={[num ?? (typeof def === 'number' ? def : min!)]}
              onValueChange={(v) => set(Array.isArray(v) ? v[0] : v)}
            />
          )}
          <Input
            id={id}
            type="number"
            className={showSlider ? 'w-24' : ''}
            min={min}
            max={max}
            step={step}
            placeholder={placeholder}
            value={num ?? ''}
            onChange={(e) => set(e.target.value === '' ? undefined : t === 'integer' ? parseInt(e.target.value, 10) : parseFloat(e.target.value))}
          />
        </div>
      </div>
    )
  }

  if (t === 'object' && base.properties) {
    // a group of settings (e.g. the animations of a character): its own fields, stored together
    const group = (value as Values | undefined) ?? {}
    return (
      <fieldset className="grid gap-4 rounded-xl border p-4">
        <legend className="px-1 text-sm font-medium">{humanize(name)}</legend>
        {Object.entries(base.properties).map(([k, schema]) => (
          <Field key={k} name={k} schema={schema} value={group[k]} required={false} root={root} set={(v) => {
            const next = { ...group }
            if (v === undefined) delete next[k]
            else next[k] = v
            set(Object.keys(next).length ? next : undefined)
          }} />
        ))}
      </fieldset>
    )
  }

  if (t === 'array') {
    const arr = Array.isArray(value) ? (value as string[]) : []
    const choices = base.items && resolve(base.items, root).enum?.map(String)
    if (choices) {
      return (
        <div role="group" aria-label={humanize(name)}>
          <FieldLabel name={name} schema={base} required={required} />
          <div className="flex flex-wrap gap-1.5">
            {choices.map((c) => {
              const on = arr.includes(c)
              return (
                <button key={c} type="button" aria-pressed={on} onClick={() => { const next = on ? arr.filter((x) => x !== c) : [...arr, c]; set(next.length ? next : undefined) }}
                  className={cn('h-8 rounded-full border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring', on ? 'border-primary/50 bg-primary/15 font-medium text-primary' : 'text-foreground/80 hover:bg-foreground/6')}>
                  {optionLabel(c)}
                </button>
              )
            })}
          </div>
        </div>
      )
    }
    const isColor = /palette|colors?$/.test(name)
    return (
      <div>
        <FieldLabel name={name} schema={base} required={required} htmlFor={id} />
        <Input
          id={id}
          placeholder={isColor ? '#1a1c2c, #5d275d, ...' : tr('comma-separated')}
          defaultValue={arr.join(', ')}
          onBlur={(e) => {
            const items = e.target.value.split(',').map((s) => s.trim()).filter(Boolean)
            set(items.length ? items : undefined)
          }}
        />
        {isColor && arr.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {arr.map((c) => (
              <span key={c} className="size-4 rounded-sm border" style={{ background: c }} title={c} />
            ))}
          </div>
        )}
      </div>
    )
  }

  // a choice or a vector (an origin: "center" or "0, 1, 0")
  if (base.anyOf?.some((o) => typeOf(resolve(o, root)) === 'array')) {
    return (
      <div>
        <FieldLabel name={name} schema={base} required={required} htmlFor={id} />
        <Input id={id} placeholder={placeholder} defaultValue={Array.isArray(value) ? value.join(', ') : value === undefined ? '' : String(value)}
          onBlur={(e) => {
            const text = e.target.value.trim()
            const numbers = text.split(/[,;\s]+/).filter(Boolean).map(Number)
            set(text === '' ? undefined : numbers.every(Number.isFinite) ? numbers : text)
          }} />
      </div>
    )
  }

  // string
  const str = value === undefined ? '' : String(value)
  if (LONG_TEXT.has(name)) {
    return (
      <div>
        <FieldLabel name={name} schema={base} required={required} htmlFor={id} />
        <Textarea id={id} rows={3} placeholder={placeholder} value={str} onChange={(e) => set(e.target.value)} />
      </div>
    )
  }
  const isHex = /color|outline/.test(name)
  return (
    <div>
      <FieldLabel name={name} schema={base} required={required} htmlFor={id} />
      <div className="flex items-center gap-2">
        {isHex && (
          <input
            type="color"
            className="size-8 shrink-0 cursor-pointer rounded border bg-transparent"
            value={/^#[0-9a-f]{6}$/i.test(str) ? str : '#000000'}
            onChange={(e) => set(e.target.value)}
          />
        )}
        <Input id={id} placeholder={placeholder} value={str} onChange={(e) => set(e.target.value)} />
      </div>
    </div>
  )
}
