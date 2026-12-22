// Import of external files with per-format options. Each file shows the importer the server will use
// (by extension, from /api/import/formats) and, if it has options, their form. Images can be imported
// as they are or as a sprite sheet (becomes an animation; individual slices stay in the Slice tab).
import { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { FileUp, Loader2, X } from 'lucide-react'
import { toast } from 'sonner'
import { api, type ImporterInfo, type Project } from '../api'
import { SchemaForm, type Values } from '../SchemaForm'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'

const IMAGE = ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp']
const LAYERED = ['.pxo', '.psd', '.kra'] // read in the browser, become .aseprite with the layers
const ext = (name: string) => (name.includes('.') ? '.' + name.split('.').pop()!.toLowerCase() : '')

const RAW_LABEL: Record<string, string> = {
  '.png': tr('Image'), '.jpg': tr('Image'), '.jpeg': tr('Image'), '.webp': tr('Image'), '.gdshader': tr('Godot shader (file)'), '.fbx': tr('File (no conversion)'),
}

type Entry = { file: File; importer: string; values: Values }

/** Importers that can handle the file: the first is the one the server uses without options. */
function candidates(formats: ImporterInfo[], name: string): ImporterInfo[] {
  const e = ext(name)
  return formats.filter((f) => f.exts.includes(e))
}

function defaultImporter(list: ImporterInfo[], name: string): string {
  const e = ext(name)
  // sprite sheet only with options; static .png/.gif files fall back to copy/conversion
  const auto = list.filter((f) => f.id !== '2d.spritesheet')
  if (['.png', '.jpg', '.jpeg', '.webp'].includes(e)) return 'auto'
  if (LAYERED.includes(e)) return 'layers'
  return auto[0]?.id ?? 'auto'
}

export function ImportDialog({ project, folder, files, onClose, initialImporter }: {
  project: Project
  folder?: string
  files: File[]
  onClose: () => void
  /** importer pre-chosen for all (e.g. 'slice-editor' coming from the Slice sheet button) */
  initialImporter?: string
}) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const formats = useQuery({ queryKey: ['import-formats'], queryFn: api.importFormats, staleTime: 60_000 })
  const [entries, setEntries] = useState<Entry[] | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const list: Entry[] = useMemo(() => {
    if (entries) return entries
    if (!formats.data) return []
    return files.map((file) => ({
      file,
      importer: initialImporter && (initialImporter !== 'slice-editor' || IMAGE.includes(ext(file.name))) ? initialImporter : defaultImporter(candidates(formats.data!, file.name), file.name),
      values: {},
    }))
  }, [entries, files, formats.data, initialImporter])
  const update = (i: number, patch: Partial<Entry>) => setEntries(list.map((e, k) => (k === i ? { ...e, ...patch } : e)))
  const remove = (i: number) => {
    const next = list.filter((_, k) => k !== i)
    if (!next.length) onClose()
    setEntries(next)
  }

  const run = async () => {
    const failed: Entry[] = []
    let openEditor: string | null = null
    for (const [i, e] of list.entries()) {
      setBusy(`${i + 1}/${list.length}: ${e.file.name}`)
      let options: Record<string, unknown> = { ...e.values }
      if (e.importer === '2d.spritesheet' && !['mode', 'columns', 'rows', 'cell_width', 'cell_height', 'rects', 'descriptor'].some((k) => k in options))
        options = { ...options, mode: 'auto' }
      if (e.importer === 'auto' || e.importer === 'slice-editor' || e.importer === 'layers') options = {}
      try {
        let file = e.file
        if (e.importer === 'layers') {
          const { layeredUpload } = await import('@/modalities/2d/sprite/formats/layered')
          const r = await layeredUpload(file)
          if (r.note) toast.warning(r.note)
          file = r.file
        }
        const av = await api.uploadAsset(project.slug, file, { folder: folder || undefined, options })
        if (e.importer === 'slice-editor') openEditor = `/p/${project.slug}/a/${av.slug}/${av.version}?tab=slice`
        const how = (av.extra?.import as { importer?: string } | undefined)?.importer
        toast.success(`${e.file.name} → ${av.slug}`, { description: how ? `${how} · ${av.kind}` : `${av.modality}/${av.kind}` })
      } catch (err) {
        toast.error(`${e.file.name}: ${String(err)}`)
        failed.push(e)
      }
    }
    setBusy(null)
    qc.invalidateQueries({ queryKey: ['assets', project.slug] })
    qc.invalidateQueries({ queryKey: ['folders', project.slug] })
    if (!failed.length) onClose()
    if (openEditor && !failed.length) nav(openEditor)
    else setEntries(failed) // only the ones that failed stay for another try
  }

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{tr('Import {count} file(s){value}', { count: list.length, value: folder ? tr(' into {folder}', { folder }) : '' })}</DialogTitle>
          <DialogDescription>
            {tr('Formats with conversion: layered Aseprite, Pixelorama, Krita and PSD, animated GIF/APNG/WebP, sprite sheets, BMP/TIFF/TGA/PSD, 3D meshes, audio, video, GLSL shaders and JSON particles. Everything else is imported as is.')}
          </DialogDescription>
        </DialogHeader>
        {formats.isLoading && <p className="text-sm text-muted-foreground">{tr('Loading formats…')}</p>}
        <div className="grid gap-3">
          {list.map((e, i) => {
            const cands = candidates(formats.data ?? [], e.file.name)
            const current = cands.find((c) => c.id === e.importer)
            const choices = [
              ...(LAYERED.includes(ext(e.file.name)) ? [{ id: 'layers', title: tr('Layered (editable in the sprite editor)'), description: tr('Read in the browser: layers, groups, opacity, blend modes and (in .pxo/.kra) frames and tags become an .aseprite; the image/animation is generated from it.') }] : []),
              ...(IMAGE.includes(ext(e.file.name)) || !cands.length ? [{ id: 'auto', title: RAW_LABEL[ext(e.file.name)] ?? tr('Automatic') }] : []),
              ...(IMAGE.includes(ext(e.file.name)) ? [{ id: 'slice-editor', title: tr('Sprite sheet → slice in editor'), description: tr('Imports the image and opens the slice editor (grid, auto-detect or rectangles): each sprite becomes an asset and/or an animation.') }] : []),
              ...cands.filter((c) => c.id !== '2d.animated_image' || ext(e.file.name) !== '.png'),
            ]
            return (
              <div key={i} className="rounded-md border p-3">
                <div className="mb-2 flex items-center gap-2">
                  <FileUp className="size-4 shrink-0 text-muted-foreground" />
                  <span className="truncate text-sm font-medium" title={e.file.name}>{e.file.name}</span>
                  <span className="text-xs text-muted-foreground">{tr('{size} KB', { size: (e.file.size / 1024).toFixed(0) })}</span>
                  <Button size="icon-xs" variant="ghost" className="ml-auto" onClick={() => remove(i)} disabled={!!busy} title={tr('Remove from list')}><X /></Button>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {choices.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => update(i, { importer: c.id, values: {} })}
                      className={cn('rounded-md border px-2 py-0.5 text-xs', e.importer === c.id ? 'border-primary bg-primary/10' : 'hover:bg-muted')}
                      title={'description' in c ? (c as { description?: string }).description : undefined}
                    >
                      {c.id === '2d.spritesheet' ? tr('Sprite sheet → animation') : c.title}
                    </button>
                  ))}
                </div>
                {e.importer === 'layers' && <p className="mt-2 text-xs text-muted-foreground">{choices[0].description}</p>}
            {(current?.description || e.importer === 'slice-editor') && (
                  <p className="mt-2 text-xs text-muted-foreground">
                    {e.importer === 'slice-editor' ? tr('Imports the image and opens the slice editor: define the grid (or detect it), choose the cells and generate one asset per sprite and/or an animation.') : current?.description}
                  </p>
                )}
                {current?.options_schema && (
                  <SchemaForm
                    className="mt-2"
                    schema={current.options_schema}
                    value={e.values}
                    onChange={(v) => update(i, { values: v })}
                    hidden={['descriptor', 'descriptor_file', 'rects', 'auto_descriptor']}
                  />
                )}
              </div>
            )
          })}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose} disabled={!!busy}>{tr('Cancel')}</Button>
          <Button onClick={run} disabled={!!busy || !list.length}>
            {busy ? <Loader2 className="animate-spin" /> : <FileUp />} {busy ?? tr('Import')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
