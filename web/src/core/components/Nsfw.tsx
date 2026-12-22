import { useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Eye, EyeOff, ShieldAlert } from 'lucide-react'
import { toast } from 'sonner'
import { api, type Project } from '../api'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { tr } from '@/core/i18n'

const KEY = (slug: string) => `forge.nsfw.reveal.${slug}`

function readReveal(slug: string) {
  try {
    return localStorage.getItem(KEY(slug)) === '1'
  } catch {
    return false
  }
}

/** Blurs thumbnails (via [data-nsfw=hidden] on <html>) while the page of an 18+ project is open. */
export function useNsfwBlur(project: Project | undefined) {
  const [reveal, setReveal] = useState(() => (project ? readReveal(project.slug) : false))
  useEffect(() => {
    if (project) setReveal(readReveal(project.slug))
  }, [project?.slug])
  useEffect(() => {
    const el = document.documentElement
    if (project?.nsfw) el.dataset.nsfw = reveal ? 'shown' : 'hidden'
    else delete el.dataset.nsfw
    return () => {
      delete el.dataset.nsfw
    }
  }, [project?.nsfw, reveal])
  const toggle = () => {
    if (!project) return
    const v = !reveal
    setReveal(v)
    try {
      localStorage.setItem(KEY(project.slug), v ? '1' : '0')
    } catch {
      /* no storage */
    }
  }
  return { reveal, toggle }
}

export function NsfwBadge({ project }: { project: Project }) {
  const { reveal, toggle } = useNsfwBlur(project)
  if (!project.nsfw) return null
  return (
    <button onClick={toggle} title={reveal ? tr('hide thumbnails') : tr('show thumbnails')}
      className="inline-flex items-center gap-1 rounded bg-rose-600/90 px-1.5 py-0.5 text-xs font-semibold text-white">
      {tr('18+')} {reveal ? <Eye className="size-3" /> : <EyeOff className="size-3" />}
    </button>
  )
}

/** Project settings section: turns 18+ mode on/off with an age confirmation. */
export function NsfwSettings({ project }: { project: Project }) {
  const qc = useQueryClient()
  const [ask, setAsk] = useState(false)
  const [adult, setAdult] = useState(false)
  const m = useMutation({
    mutationFn: (enabled: boolean) => api.setNsfw(project.slug, enabled, enabled && adult),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ['project', project.slug] })
      qc.invalidateQueries({ queryKey: ['projects'] })
      toast.success(p.nsfw ? tr('18+ mode enabled') : tr('18+ mode disabled'))
      setAsk(false)
      setAdult(false)
    },
    onError: (e) => toast.error(String(e)),
  })
  return (
    <section className="grid gap-3">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold"><ShieldAlert className="size-5" />{' '}{tr('Adult content (18+)')}</h2>
          <p className="text-sm text-muted-foreground">
            {tr('Allows generating adult content in this project. Thumbnails are blurred by default, and the automatic critic (Claude API) and previews for agents are disabled. References to minors are always refused.')}
          </p>
        </div>
        <Switch checked={Boolean(project.nsfw)} disabled={m.isPending} onCheckedChange={(v) => (v ? setAsk(true) : m.mutate(false))} />
      </div>
      <Dialog open={ask} onOpenChange={setAsk}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{tr('Enable 18+ content?')}</DialogTitle>
            <DialogDescription>
              {tr('This project will start accepting prompts with adult content. All characters must be adults — any reference to minors is refused. Do not use images of real people without consent.')}
            </DialogDescription>
          </DialogHeader>
          <Label className="flex items-center gap-2 text-sm">
            <Checkbox checked={adult} onCheckedChange={(v) => setAdult(Boolean(v))} />{' '}{tr('I confirm that I am 18 or older.')}
          </Label>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAsk(false)}>{tr('Cancel')}</Button>
            <Button variant="destructive" disabled={!adult || m.isPending} onClick={() => m.mutate(true)}>{tr('Enable')}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
