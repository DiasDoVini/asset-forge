// Image → 3D: extra reference images of the same subject, one per side (the input image is the front).
// Shown right below the main input, with the same picker (project assets, versions or an uploaded file).
import { AssetPicker } from "@/core/components/AssetPicker"
import { Disclosure, type FieldCtx } from "@/core/SchemaForm"
import { tr } from '@/core/i18n'

// "left" = the subject's own left side: in the picture it faces the left of the image (Hunyuan3D-2mv convention)
const SIDES = [
  ["left", tr('Left'), tr('left side of the object: it faces the left of the image')],
  ["back", tr('Rear'), tr('object seen from behind')],
  ["right", tr('Right'), tr('right side of the object: it faces the right of the image')],
] as const

export function SideViewsField({ value, set, project, schema }: FieldCtx & { project: string }) {
  // the same field serves 3d.image_to_3d (shape) and 3d.texture_ai (colors)
  const forShape = (schema.description ?? "").includes("multi-view")
  const cloud = forShape && !(schema.description ?? "").includes("Hunyuan")
  const views = (value as Record<string, string> | undefined) ?? {}
  const update = (side: string, ref: string | undefined) => {
    const next = { ...views }
    if (ref) next[side] = ref
    else delete next[side]
    set(Object.keys(next).length ? next : undefined)
  }
  const count = Object.keys(views).length
  return (
    <Disclosure defaultOpen={count > 0} title={tr('Other views of the same object')} hint={count ? tr('{count} chosen', { count }) : tr('optional')}>
      <div className="grid gap-2">
        <p className="text-xs text-muted-foreground">
          {tr('optional; {forShape}. Left/right are the object\'s own sides', { forShape: forShape ? tr('the input above is the front') : tr('the front is the model\'s source image') })}
        </p>
      {SIDES.map(([side, label, hint]) => (
        <div key={side} className="grid grid-cols-[4.5rem_minmax(0,1fr)] items-center gap-2" title={hint}>
          <span className="text-xs text-muted-foreground">{label}</span>
          <AssetPicker project={project} value={views[side]} onChange={(v) => update(side, v)} placeholder={tr('Choose {label} view', { label: label.toLowerCase() })} />
        </div>
      ))}
      <p className="text-xs text-muted-foreground">
        {!forShape
          ? tr('Projection method: the given views replace the AI-generated ones. Views saved by Image → 3D multi-view are used automatically.')
          : cloud
            ? tr('Straight-on views, with the sides at 90°, give the best proportions.')
            : count
            ? tr('{count} images: uses Hunyuan3D 2.0 multi-view (hidden sides and more faithful proportions). Use straight-on views: the exact front as input and the sides at 90°; a 3/4 front confuses the model.', { count: count + 1 })
            : tr('Input only: uses the generation method chosen above.')}
      </p>
      </div>
    </Disclosure>
  )
}
