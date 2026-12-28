// "New sprite": creates a blank 2D asset (size and number of frames) and opens it in the sprite editor.
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { Loader2, PenTool } from 'lucide-react'
import { toast } from 'sonner'
import type { Project } from '@/core/api'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { blankDoc } from './doc'
import { saveAsNew } from './io'
import { tr } from '@/core/i18n'

const SIZES = [16, 32, 48, 64, 128, 256]

export function NewSpriteButton({ project, folder, className, label = tr('New sprite') }: { project: Project; folder?: string; className?: string; label?: string }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('sprite')
  const [w, setW] = useState(32)
  const [h, setH] = useState(32)
  const [frames, setFrames] = useState(1)
  const [busy, setBusy] = useState(false)
  const qc = useQueryClient()
  const nav = useNavigate()

  const create = async () => {
    setBusy(true)
    try {
      const v = await saveAsNew(project, blankDoc(w, h, frames), name.trim() || 'sprite', folder)
      qc.invalidateQueries({ queryKey: ['assets', project.slug] })
      setOpen(false)
      nav(`/p/${project.slug}/a/${v.slug}/${v.version}?tab=sprite`)
    } catch (e) {
      toast.error(String(e))
    } finally {
      setBusy(false)
    }
  }

  const clamp = (v: string) => Math.max(1, Math.min(2048, Math.round(Number(v) || 1)))

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button size="sm" variant="outline" className={className} title={tr('Blank sprite with layers and frames (Aseprite-style editor)')} />}>
        <PenTool />{' '}{label}
      </DialogTrigger>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>{tr('New sprite')}</DialogTitle>
          <DialogDescription>{tr('Opens in the editor with layers, frames and a timeline.')}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 text-sm">
          <label className="grid gap-1">{tr('Name')}<Input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <div className="grid grid-cols-3 gap-2">
            <label className="grid gap-1">{tr('Width')}<Input type="number" value={w} onChange={(e) => setW(clamp(e.target.value))} /></label>
            <label className="grid gap-1">{tr('Height')}<Input type="number" value={h} onChange={(e) => setH(clamp(e.target.value))} /></label>
            <label className="grid gap-1">{tr('Frames')}<Input type="number" value={frames} onChange={(e) => setFrames(Math.min(256, clamp(e.target.value)))} /></label>
          </div>
          <div className="flex flex-wrap gap-1">
            {SIZES.map((s) => (
              <Button key={s} size="xs" variant={w === s && h === s ? 'secondary' : 'outline'} onClick={() => { setW(s); setH(s) }}>{s}×{s}</Button>
            ))}
          </div>
        </div>
        <DialogFooter>
          <Button onClick={create} disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : <PenTool />}{' '}{tr('Create')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
