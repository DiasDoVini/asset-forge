import { useState, type ReactElement } from 'react'
import { useNavigate } from 'react-router'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api } from '../api'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { tr } from '@/core/i18n'

export function CreateProjectDialog({ trigger }: { trigger: ReactElement }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [style, setStyle] = useState('')
  const [description, setDescription] = useState('')
  const qc = useQueryClient()
  const nav = useNavigate()
  const create = useMutation({
    mutationFn: () => api.createProject({ slug: name, name, description, style: { prompt: style } }),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ['projects'] })
      setOpen(false)
      setName('')
      setStyle('')
      setDescription('')
      nav(`/p/${p.slug}`)
    },
    onError: (e) => toast.error(String(e)),
  })

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={trigger} />
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{tr('New project')}</DialogTitle>
          <DialogDescription>{tr('The project style is applied to every generation (2D and 3D). You can refine it later in the Style tab.')}</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (name.trim()) create.mutate()
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor="pname">{tr('Name')}</Label>
            <Input id="pname" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder={tr('My Game')} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="pstyle">{tr('Visual style')}</Label>
            <Textarea id="pstyle" rows={3} value={style} onChange={(e) => setStyle(e.target.value)} placeholder={tr('16-bit pixel art, dark fantasy, muted palette, top-down view')} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="pdesc">{tr('Description')}</Label>
            <Input id="pdesc" value={description} onChange={(e) => setDescription(e.target.value)} placeholder={tr('optional')} />
          </div>
          <DialogFooter>
            <Button type="submit" disabled={!name.trim() || create.isPending}>{tr('Create')}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
