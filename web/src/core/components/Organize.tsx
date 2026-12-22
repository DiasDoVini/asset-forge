// Reusable organization controls: folder selector (with "new folder") and category selector.
import type { Category, Project } from '../api'
import { useFolders } from './FolderTree'
import { cn } from '@/lib/utils'
import { useConfirm } from './ConfirmDialog'
import { NativeSelect } from '@/components/ui/native-select'
import { tr } from '@/core/i18n'

export const NEW_FOLDER = '__new__'

export function categoryOf(project: Project, id: string | null | undefined): Category | undefined {
  return id ? project.categories?.find((c) => c.id === id) : undefined
}

/** Folder <select>: '' = no folder. The "New folder…" option asks for the path. */
export function FolderSelect({ project, value, onChange, className, allowKeep }: {
  project: Project
  value: string | undefined
  onChange: (v: string | undefined) => void
  className?: string
  allowKeep?: string // label for "don't change"/"automatic" (value undefined)
}) {
  const { prompt: askText } = useConfirm()
  const folders = useFolders(project.slug)
  const paths = folders.data?.folders.map((f) => f.path) ?? project.folders ?? []
  return (
    <NativeSelect
      aria-label={tr('Folder')}
      size={className?.includes('h-7') ? 'sm' : 'default'}
      className={cn(className?.replace('h-7', ''))}
      wrapperClassName={className?.includes('w-full') ? 'w-full' : undefined}
      value={value === undefined ? '__keep__' : value}
      onChange={async (e) => {
        const v = e.target.value
        if (v === '__keep__') return onChange(undefined)
        if (v === NEW_FOLDER) {
          const p = await askText({ title: tr('New folder'), label: tr('Path'), placeholder: tr('Characters/Knight'), confirmLabel: tr('Use') })
          if (p?.trim()) onChange(p.trim())
          return
        }
        onChange(v)
      }}
    >
      {allowKeep && <option value="__keep__">{allowKeep}</option>}
      <option value="">{tr('/ (no folder)')}</option>
      {value && !paths.includes(value) && <option value={value}>{tr('/{value} (new)', { value })}</option>}
      {paths.map((p) => (
        <option key={p} value={p}>{'  '.repeat(p.split('/').length - 1)}/{p.split('/').pop()}</option>
      ))}
      <option value={NEW_FOLDER}>{tr('+ New folder…')}</option>
    </NativeSelect>
  )
}

export function CategorySelect({ project, value, onChange, className, allowKeep }: {
  project: Project
  value: string | null | undefined // undefined = don't change; null = no category
  onChange: (v: string | null | undefined) => void
  className?: string
  allowKeep?: string
}) {
  return (
    <NativeSelect
      aria-label={tr('Category')}
      size={className?.includes('h-7') ? 'sm' : 'default'}
      className={cn(className?.replace('h-7', ''))}
      wrapperClassName={className?.includes('w-full') ? 'w-full' : undefined}
      value={value === undefined ? '__keep__' : value ?? '__none__'}
      onChange={(e) => onChange(e.target.value === '__keep__' ? undefined : e.target.value === '__none__' ? null : e.target.value)}
    >
      {allowKeep && <option value="__keep__">{allowKeep}</option>}
      <option value="__none__">{tr('No category')}</option>
      {(project.categories ?? []).map((c) => <option key={c.id} value={c.id}>{tr(c.name)}</option>)}
    </NativeSelect>
  )
}

export function CategoryDot({ category, className }: { category?: Category; className?: string }) {
  if (!category) return null
  return <span className={cn('inline-block size-2 shrink-0 rounded-full', className)} style={{ background: category.color }} title={tr(category.name)} />
}
