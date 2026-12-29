// Search across the sources, collections that match visually, and the grid of results.
import { useEffect, useState } from 'react'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { Box, ExternalLink, Image as ImageIcon, Loader2, Package, Palette, Search, SunMedium, Volume2, X } from 'lucide-react'
import { toast } from 'sonner'
import { api, type Project } from '@/core/api'
import { useConfirm } from '@/core/components/ConfirmDialog'
import { EmptyState, ErrorState, LoadingState } from '@/core/components/PageState'
import { language, tr } from '@/core/i18n'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { cn } from '@/lib/utils'
import { ItemDialog } from './ItemDialog'
import { LicenseBadge } from './LicenseBadge'
import { libraryApi, STYLE_LABEL, TYPE_LABEL, type Collection, type Filters, type ItemType, type LibraryItem, type Sources } from './api'

const ICON = { model: Box, material: ImageIcon, hdri: SunMedium, pack: Package, sound: Volume2, image: ImageIcon }

export function Picture({ src, type, className }: { src: string | null; type: ItemType; className?: string }) {
  const [failed, setFailed] = useState<string | null>(null)
  const Icon = ICON[type]
  return (
    <div className={cn('flex items-center justify-center overflow-hidden bg-muted/50', className)}>
      {src && failed !== src
        ? <img src={src} alt="" loading="lazy" className="size-full object-cover" onError={() => setFailed(src)} />
        : <Icon className="size-8 text-muted-foreground/60" />}
    </div>
  )
}

export function BrowseTab({ sources, project, params, patch }: {
  sources: Sources
  project?: Project
  params: URLSearchParams
  patch: (v: Record<string, string>) => void
}) {
  const get = (k: string) => params.get(k) ?? ''
  const filters: Filters = { q: get('q'), type: get('type'), style: get('style'), source: get('source'), collection: get('collection') }
  const [text, setText] = useState(filters.q)
  const [open, setOpen] = useState<LibraryItem | null>(null)
  const collection = sources.collections.find((c) => c.id === filters.collection)

  useEffect(() => {
    if (text.trim() === filters.q) return
    const t = setTimeout(() => patch({ q: text.trim() }), 450)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text])

  const results = useInfiniteQuery({
    queryKey: ['library-search', filters],
    queryFn: ({ pageParam }) => libraryApi.search(filters, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.more ? last.offset + last.limit : undefined),
    staleTime: 10 * 60_000,
  })
  const pages = results.data?.pages ?? []
  const items = [...new Map(pages.flatMap((p) => p.items).map((i) => [i.id, i])).values()]
  const errors = pages[0]?.errors ?? {}
  const providers = Object.fromEntries(sources.search.map((s) => [s.id, s]))
  const bare = !filters.q && !filters.type && !filters.style && !filters.source && !filters.collection

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-52 flex-1">
          <Search className="absolute top-2 left-2 size-4 text-muted-foreground" aria-hidden />
          <Input className="pl-8" value={text} onChange={(e) => setText(e.target.value)} aria-label={tr('Search the library')}
            placeholder={tr('Search: barrel, mossy rock, brick wall, night sky…')} />
        </div>
        <NativeSelect aria-label={tr('Type')} value={filters.type} onChange={(e) => patch({ type: e.target.value })}>
          <option value="">{tr('All types')}</option>
          {(['model', 'material', 'hdri', 'pack'] as const).map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}
        </NativeSelect>
        <NativeSelect aria-label={tr('Style')} value={filters.style} onChange={(e) => patch({ style: e.target.value })} disabled={Boolean(collection)}>
          <option value="">{tr('All styles')}</option>
          {(['lowpoly', 'realistic'] as const).map((s) => <option key={s} value={s}>{STYLE_LABEL[s]}</option>)}
        </NativeSelect>
        <NativeSelect aria-label={tr('Source')} value={filters.source} onChange={(e) => patch({ source: e.target.value })}>
          <option value="">{tr('All sources')}</option>
          {sources.search.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
        </NativeSelect>
      </div>

      {bare && (
        <section>
          <h2 className="text-base font-medium">{tr('Collections that match')}</h2>
          <p className="mb-2 text-xs text-muted-foreground">{tr('Pieces with the same look, so that the game keeps one style. Each collection can also set the style of the project, for what you generate with AI.')}</p>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
            {sources.collections.map((c) => (
              <button key={c.id} type="button" onClick={() => patch({ collection: c.id })}
                className="group flex overflow-hidden rounded-lg border bg-card text-left hover:border-primary focus-visible:ring-2 focus-visible:ring-ring">
                <Picture src={c.cover} type="pack" className="relative hidden w-24 shrink-0 sm:flex [&_img]:absolute [&_img]:inset-0" />
                <span className="min-w-0 space-y-1 p-3">
                  <span className="block text-sm font-medium">{c.title}</span>
                  <span className="line-clamp-2 block text-xs text-muted-foreground">{c.description}</span>
                </span>
              </button>
            ))}
          </div>
        </section>
      )}
      {collection && <CollectionBar c={collection} project={project} onClose={() => patch({ collection: '' })} />}

      <section>
        <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          {pages[0] && <span role="status">{tr('{n} results', { n: pages[0].total.toLocaleString(language()) })}</span>}
          {results.isFetching && <Loader2 className="size-3.5 animate-spin" aria-label={tr('Searching…')} />}
          <span className="ml-auto flex flex-wrap gap-3">
            {sources.search.map((s) => (
              <a key={s.id} href={s.home} target="_blank" rel="noreferrer" title={s.description} className="inline-flex items-center gap-1 hover:text-foreground hover:underline">
                {s.credit || s.title}<ExternalLink className="size-3" />
              </a>
            ))}
          </span>
        </div>
        {Object.entries(errors).map(([id, e]) => (
          <p key={id} role="alert" className="mb-2 rounded-md border border-amber-500/40 px-3 py-1.5 text-xs text-amber-300">{providers[id]?.title}: {e}</p>
        ))}
        {results.isError && <ErrorState error={results.error} retry={() => results.refetch()} />}
        {results.isLoading && <LoadingState label={tr('Searching…')} />}
        {!results.isLoading && !results.isError && !items.length && (
          <EmptyState icon={<Search />} title={tr('Nothing found')} description={tr('Try another word, or remove a filter. What does not exist ready-made can be generated in the project.')} />
        )}
        <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
          {items.map((i) => (
            <button key={i.id} type="button" onClick={() => setOpen(i)}
              className="overflow-hidden rounded-lg border bg-card text-left hover:border-primary focus-visible:ring-2 focus-visible:ring-ring">
              <div className="relative">
                <Picture src={i.thumb} type={i.type} className={cn('aspect-square', i.type === 'model' && !i.pack_picture && '[&_img]:object-contain')} />
                <Badge variant="secondary" className="absolute top-1.5 left-1.5 bg-background/85">{i.type === 'pack' ? tr('Pack · {n} models', { n: i.count }) : TYPE_LABEL[i.type]}</Badge>
              </div>
              <div className="space-y-1 p-2">
                <div className="truncate text-sm font-medium" title={i.title}>{i.title}</div>
                <div className="truncate text-xs text-muted-foreground">
                  {i.pack_picture && i.type !== 'pack' ? tr('from {pack}', { pack: providers[i.provider]?.groups.find((g) => g.id === i.group)?.title ?? '' }) : providers[i.provider]?.title}
                </div>
                <LicenseBadge license={i.license} />
              </div>
            </button>
          ))}
        </div>
        {results.hasNextPage && (
          <div className="mt-4 flex justify-center">
            <Button variant="outline" onClick={() => results.fetchNextPage()} disabled={results.isFetchingNextPage}>
              {results.isFetchingNextPage && <Loader2 className="animate-spin" />}{tr('Show more')}
            </Button>
          </div>
        )}
      </section>
      {open && <ItemDialog item={open} provider={providers[open.provider]} project={project} onClose={() => setOpen(null)} />}
    </div>
  )
}

function CollectionBar({ c, project, onClose }: { c: Collection; project?: Project; onClose: () => void }) {
  const { confirm: ask } = useConfirm()
  const qc = useQueryClient()
  const current = project?.style.prompt ?? ''
  const same = current === c.style_prompt

  const apply = async () => {
    if (!project) return
    if (current && !(await ask({
      title: tr('Replace the style of {project}?', { project: project.name }),
      description: <>{tr('Current style:')} <em>{current}</em></>,
      confirmLabel: tr('Replace'),
    }))) return
    try {
      await api.patchProject(project.slug, { style: { ...project.style, prompt: c.style_prompt } })
      qc.invalidateQueries({ queryKey: ['projects'] })
      qc.invalidateQueries({ queryKey: ['project', project.slug] })
      toast.success(tr('Style of {project} updated', { project: project.name }))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <div className="flex flex-wrap items-start gap-3 rounded-lg border bg-card p-3">
      <Picture src={c.cover} type="pack" className="size-16 shrink-0 rounded-md" />
      <div className="min-w-0 flex-1 space-y-1">
        <h2 className="text-sm font-medium">{c.title}</h2>
        <p className="text-xs text-muted-foreground">{c.description}</p>
        <p className="text-xs text-muted-foreground"><span className="font-medium text-foreground/80">{tr('Style for AI:')}</span> {c.style_prompt}</p>
      </div>
      <div className="flex gap-1.5">
        {project && (
          <Button size="sm" variant="outline" disabled={same} onClick={apply} title={tr('What you generate with AI in the project will follow this look')}>
            <Palette />{' '}{same ? tr('In use in the project') : tr('Use this style in the project')}
          </Button>
        )}
        <Button size="icon-sm" variant="ghost" aria-label={tr('Leave the collection')} title={tr('Leave the collection')} onClick={onClose}><X /></Button>
      </div>
    </div>
  )
}
