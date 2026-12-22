// Palette panel: swatches (left = foreground color, right = background, Shift = range), edit the selected
// color, add/remove/move, sort, ramp, extract from the sprite, reduce, preset palettes, project palette
// and import/export (.gpl, .pal, .hex, .txt, .ase, PNG, .aseprite).
import { useState } from 'react'
import { ArrowLeft, ArrowRight, ChevronDown, Minus, Plus } from 'lucide-react'
import { toast } from 'sonner'
import { downloadBlob } from '@/core/api'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuSub, DropdownMenuSubContent,
  DropdownMenuSubTrigger, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { hex, parseHex, ramp, reducePalette, sortPalette, uniqueColors, type SortKey } from './color'
import { removePaletteColors, replacePalette, setPaletteColor } from './colorOps'
import type { SpriteDoc } from './doc'
import { exportPalette, PRESETS, readPalette, type PaletteFormat } from './paletteIO'
import type { RGBA } from './raster'
import { tr } from '@/core/i18n'

const css = (c: RGBA) => `rgba(${c[0]},${c[1]},${c[2]},${c[3] / 255})`

export function PalettePanel({ doc, commit, fg, setFg, setBg, projectPalette, saveProjectPalette }: {
  doc: SpriteDoc
  commit: (d: SpriteDoc) => void
  fg: RGBA
  setFg: (c: RGBA) => void
  setBg: (c: RGBA) => void
  projectPalette: RGBA[]
  saveProjectPalette: (p: RGBA[]) => Promise<void>
}) {
  const [sel, setSel] = useState<[number, number] | null>(null)
  const pal = doc.palette
  const lo = sel ? Math.min(...sel) : -1
  const hi = sel ? Math.max(...sel) : -1
  const cur = sel ? pal[sel[1]] : undefined
  const setPal = (p: RGBA[], remap = true) => commit(replacePalette(doc, p, remap))
  const allCels = () => [...new Set(Object.values(doc.cels))].map((c) => c.data)

  const importFile = () => {
    const inp = document.createElement('input')
    inp.type = 'file'
    inp.accept = '.gpl,.pal,.hex,.txt,.ase,.aseprite,.png,.gif,.bmp,.webp,image/*'
    inp.onchange = async () => {
      const f = inp.files?.[0]
      if (!f) return
      try {
        const p = await readPalette(f)
        setPal(p)
        toast.success(tr('{count} colors from {name}', { count: p.length, name: f.name }))
      } catch (e) {
        toast.error(tr('Couldn\'t read the palette: {message}', { message: e instanceof Error ? e.message : e }))
      }
    }
    inp.click()
  }
  const exportAs = async (fmt: PaletteFormat) => {
    if (!pal.length) return toast.info(tr('The palette is empty'))
    const { blob, filename } = await exportPalette(pal, fmt, tr('palette'))
    downloadBlob(blob, filename)
  }
  const move = (dir: -1 | 1) => {
    if (!sel || lo + dir < 0 || hi + dir >= pal.length) return
    const p = [...pal]
    const block = p.splice(lo, hi - lo + 1)
    p.splice(lo + dir, 0, ...block)
    setPal(p, false)
    setSel([sel[0] + dir, sel[1] + dir])
  }
  const makeRamp = () => {
    if (!sel || hi - lo < 2) return toast.info(tr('Select a range of 3+ colors (Shift+click): the endpoints become the ramp'))
    const r = ramp(pal[lo], pal[hi], hi - lo + 1)
    setPal([...pal.slice(0, lo), ...r, ...pal.slice(hi + 1)])
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1">
        <span className="mr-auto text-xs font-medium">
          {tr('Palette')}{' '}<span className="font-normal text-muted-foreground">({pal.length}{doc.colorMode === 'indexed' ? tr(', indexed') : doc.colorMode === 'gray' ? tr(', grayscale') : ''})</span>
        </span>
        <Button size="icon-xs" variant="ghost" title={tr('Add the foreground color')} disabled={pal.length >= 256} onClick={() => { setPal([...pal, fg], false); setSel([pal.length, pal.length]) }}><Plus /></Button>
        <Button size="icon-xs" variant="ghost" title={tr('Remove the selected ones (in indexed mode, the pixels go to the nearest color)')} disabled={!sel} onClick={() => {
          commit(removePaletteColors(doc, Array.from({ length: hi - lo + 1 }, (_, i) => lo + i)))
          setSel(null)
        }}><Minus /></Button>
        <Button size="icon-xs" variant="ghost" title={tr('Move left')} disabled={!sel || lo === 0} onClick={() => move(-1)}><ArrowLeft /></Button>
        <Button size="icon-xs" variant="ghost" title={tr('Move right')} disabled={!sel || hi >= pal.length - 1} onClick={() => move(1)}><ArrowRight /></Button>
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button size="xs" variant="ghost">{tr('More')}{' '}<ChevronDown /></Button>} />
          <DropdownMenuContent align="end" className="w-64">
            <DropdownMenuItem onClick={importFile}>{tr('Import palette… (.gpl .pal .hex .txt .ase PNG .aseprite)')}</DropdownMenuItem>
            <DropdownMenuSub>
              <DropdownMenuSubTrigger>{tr('Export palette')}</DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {([['gpl', 'GIMP (.gpl)'], ['pal', 'JASC (.pal)'], ['hex', 'Lospec (.hex)'], ['txt', 'Paint.NET (.txt)'], ['ase', 'Adobe (.ase)'], ['png', tr('PNG (1 px per color)')]] as const).map(([f, t]) => (
                  <DropdownMenuItem key={f} onClick={() => exportAs(f)}>{t}</DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuSub>
              <DropdownMenuSubTrigger>{tr('Preset palettes')}</DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {PRESETS.map((p) => (
                  <DropdownMenuItem key={p.name} onClick={() => setPal(p.colors)}>
                    <span className="flex gap-px">{p.colors.slice(0, 8).map((c, i) => <span key={i} className="size-2.5" style={{ background: css(c) }} />)}</span>
                    {p.name} <span className="ml-auto text-xs text-muted-foreground">{p.colors.length}</span>
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuSeparator />
            <div className="px-2 pt-1.5 pb-0.5 text-xs font-medium text-muted-foreground">{tr('From sprite')}</div>
            <DropdownMenuItem onClick={() => {
              const u = uniqueColors(allCels())
              if (!u.length) return toast.info(tr('The sprite is empty'))
              setPal(u, false)
              toast.success(tr('{count} colors{count2}', { count: u.length, count2: u.length >= 256 ? tr(' (limit of 256)') : '' }))
            }}>{tr('Extract the colors used')}</DropdownMenuItem>
            <DropdownMenuSub>
              <DropdownMenuSubTrigger>{tr('Reduce the sprite\'s colors to…')}</DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {[4, 8, 16, 32, 64].map((n) => (
                  <DropdownMenuItem key={n} onClick={() => setPal(reducePalette(allCels(), n), false)}>{tr('{n} colors (palette)', { n })}</DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuSeparator />
            <DropdownMenuSub>
              <DropdownMenuSubTrigger>{tr('Sort')}</DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {([['hue', tr('By hue')], ['luma', tr('By brightness')], ['saturation', tr('By saturation')]] as [SortKey, string][]).map(([k, t]) => (
                  <DropdownMenuItem key={k} onClick={() => setPal(sortPalette(pal, k), false)}>{t}</DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuItem onClick={makeRamp}>{tr('Ramp between the selection\'s endpoints')}</DropdownMenuItem>
            <DropdownMenuSeparator />
            <div className="px-2 pt-1.5 pb-0.5 text-xs font-medium text-muted-foreground">{tr('Project')}</div>
            <DropdownMenuItem disabled={!projectPalette.length} onClick={() => setPal(projectPalette)}>{tr('Use the project palette ({count})', { count: projectPalette.length })}</DropdownMenuItem>
            <DropdownMenuItem disabled={!pal.length} onClick={() => saveProjectPalette(pal).then(() => toast.success(tr('Palette saved in the project style')), (e) => toast.error(String(e)))}>
              {tr('Save as project palette')}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {pal.length === 0 ? (
        <p className="text-[11px] text-muted-foreground">{tr('No palette. Use “More” to import one, pick a preset or extract it from the sprite.')}</p>
      ) : (
        <div className="flex flex-wrap gap-0.5">
          {pal.map((c, i) => (
            <button
              key={i}
              className={cn('relative size-5 rounded-sm border border-black/40', i >= lo && i <= hi && 'ring-2 ring-primary ring-offset-1 ring-offset-background')}
              style={{ background: c[3] ? css(c) : 'repeating-conic-gradient(#555 0 25%, #333 0 50%) 0 0 / 8px 8px' }}
              title={tr('{i}: {hex} — left: foreground, right: background, Shift: range', { i, hex: hex(c) })}
              onClick={(e) => {
                if (e.shiftKey && sel) setSel([sel[0], i])
                else {
                  setSel([i, i])
                  setFg(c)
                }
              }}
              onContextMenu={(e) => {
                e.preventDefault()
                setBg(c)
              }}
            />
          ))}
        </div>
      )}

      {cur && sel && sel[0] === sel[1] && (
        <div className="flex items-center gap-1.5 text-xs">
          <span className="text-muted-foreground">#{sel[1]}</span>
          <input
            type="color"
            className="h-6 w-8 cursor-pointer rounded border bg-transparent"
            value={hex([cur[0], cur[1], cur[2], 255])}
            onChange={(e) => {
              const c = parseHex(e.target.value)
              if (c) commit(setPaletteColor(doc, sel[1], [c[0], c[1], c[2], cur[3]]))
            }}
            title={doc.colorMode === 'indexed' ? tr('Change the color (the pixels of this color change too)') : tr('Change the color')}
          />
          <Input
            key={hex(cur)}
            className="h-6 w-24 px-1 font-mono text-xs"
            defaultValue={hex(cur)}
            onBlur={(e) => {
              const c = parseHex(e.target.value)
              if (c) commit(setPaletteColor(doc, sel[1], c))
            }}
            onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
          />
          <span className="text-muted-foreground">α</span>
          <Input
            key={`a${cur[3]}`}
            type="number"
            min={0}
            max={255}
            className="h-6 w-14 px-1 text-xs"
            defaultValue={cur[3]}
            onBlur={(e) => commit(setPaletteColor(doc, sel[1], [cur[0], cur[1], cur[2], Math.max(0, Math.min(255, Number(e.target.value) || 0))]))}
          />
        </div>
      )}
    </div>
  )
}
