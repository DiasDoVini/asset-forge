import { Image as ImageIcon } from 'lucide-react'
import { registerModality, type PanelProps } from '@/core/registry'
import { ImageEditor } from './ImageEditor'
import { AnimationsPanel, AnimationViewer, ViewsPanel } from './animation'
import { CheckpointField, LorasField } from './ModelFields'
import { SliceEditor } from './slice/SliceEditor'
import { SpriteEditor } from './sprite/SpriteEditor'
import { tr } from '@/core/i18n'

function PalettePanel({ asset }: PanelProps) {
  const px = (asset.extra?.pixel ?? {}) as { palette?: string[]; art_size?: number[]; colors_used?: number; grid_cell?: number | null }
  if (!px.art_size) return <p className="text-xs text-muted-foreground">{tr('Not a pixelated sprite.')}</p>
  return (
    <div className="space-y-2 text-xs">
      <p>
        {tr('{art_size}×{art_size2} px art ·', { art_size: px.art_size[0], art_size2: px.art_size[1] })}{' '}{px.colors_used}{' '}{tr('colors {value}', { value: px.grid_cell ? tr(' · {grid_cell}px grid', { grid_cell: px.grid_cell }) : '' })}
      </p>
      {px.palette && (
        <div className="flex flex-wrap gap-1">
          {px.palette.map((c) => (
            <button key={c} className="size-5 rounded-sm border" style={{ background: c }} title={c} onClick={() => navigator.clipboard.writeText(c)} />
          ))}
        </div>
      )}
    </div>
  )
}

const isImage = (a: PanelProps['asset']) => a.modality === '2d' && (a.kind === 'image' || a.kind === 'sprite')

registerModality({
  name: '2d',
  title: '2D',
  icon: ImageIcon,
  viewers: [{ id: 'animation', match: (f) => f.path === 'animation.json', component: AnimationViewer, priority: 10 }],
  fields: {
    checkpoint: (ctx) => <CheckpointField {...ctx} />,
    loras: (ctx) => <LorasField {...ctx} />,
  },
  panels: [
    { id: 'edit', title: tr('Edit'), placement: 'tab', component: ImageEditor, when: (a) => isImage(a) && a.files.some((f) => f.role === 'primary' && f.mime.startsWith('image/')) },
    { id: 'sprite', title: tr('Sprite'), placement: 'tab', component: SpriteEditor, when: (a) => a.modality === '2d' && ['image', 'sprite', 'animation'].includes(a.kind) },
    { id: 'slice', title: tr('Slice'), placement: 'tab', component: SliceEditor, when: (a) => isImage(a) && a.files.some((f) => f.role === 'primary' && f.mime.startsWith('image/')) },
    { id: 'animations', title: tr('Animations'), placement: 'inspector', component: AnimationsPanel, when: isImage },
    { id: 'views', title: tr('Directions'), placement: 'inspector', component: ViewsPanel, when: isImage },
    { id: 'palette', title: tr('Pixel art'), placement: 'inspector', component: PalettePanel, when: (a) => a.kind === 'sprite' },
  ],
})
