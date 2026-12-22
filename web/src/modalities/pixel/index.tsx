// "pixel" modality (Pixel Studio): sprites on an exact canvas, edited via character map + project palette.
import { Link } from 'react-router'
import { Grid2x2, Grid2x2Plus } from 'lucide-react'
import { registerModality } from '@/core/registry'
import { Button } from '@/components/ui/button'
import { NewPixelPage } from './NewPixelPage'
import { PixelEditorTab, ReportPanel } from './PixelEditorTab'
import { PixelSpriteViewer } from './PixelSpriteViewer'
import { tr } from '@/core/i18n'

export { PixelEditor } from './PixelEditor'

registerModality({
  name: 'pixel',
  title: tr('Pixel art'),
  icon: Grid2x2,
  viewers: [{ id: 'pixel-sprite', match: (f) => f.role === 'primary' && f.path === 'sprite.png', component: PixelSpriteViewer, priority: 20 }],
  panels: [
    { id: 'pixel-edit', title: tr('Edit pixels'), placement: 'tab', component: PixelEditorTab, when: (a) => a.modality === 'pixel' },
    { id: 'pixel-report', title: tr('Validators'), placement: 'inspector', component: ReportPanel, when: (a) => a.modality === 'pixel' },
  ],
  routes: [{ path: '/p/:project/pixel/new', element: <NewPixelPage /> }],
})

/** Button that opens Pixel Studio to create a new asset (optionally already in a folder/spec). */
export function NewPixelButton({ project, folder, spec, className, size = 'sm', variant = 'outline' }: {
  project: string
  folder?: string
  spec?: string
  className?: string
  size?: 'sm' | 'default' | 'xs'
  variant?: 'outline' | 'default' | 'secondary' | 'ghost'
}) {
  const qs = new URLSearchParams()
  if (folder) qs.set('folder', folder)
  if (spec) qs.set('spec', spec)
  const s = qs.toString()
  return (
    <Button size={size} variant={variant} className={className} nativeButton={false} render={<Link to={`/p/${encodeURIComponent(project)}/pixel/new${s ? `?${s}` : ''}`} />}>
      <Grid2x2Plus />{' '}{tr('New pixel art')}
    </Button>
  )
}
