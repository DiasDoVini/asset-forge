// Options › Cloud 3D: the user's own API keys for the paid 3D services (Meshy, Tripo).
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Cloud, ExternalLink, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { api, type CloudService } from '../api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { ErrorState, LoadingState } from '../components/PageState'
import { tr } from '@/core/i18n'

const ABOUT: Record<string, { does: string; terms: string }> = {
  meshy: {
    does: tr('Text or images to 3D, texture, retopology, and a skeleton with a library of animations for bipeds and quadrupeds.'),
    terms: tr('The API needs the Pro plan or higher. Models made on a paid plan are yours; on the free plan they are CC BY 4.0 (credit to Meshy). Check the current terms on their site.'),
  },
  tripo: {
    does: tr('Text or images to 3D, texture, retopology, and a skeleton with animations for bipeds and creatures.'),
    terms: tr('Pay as you go: 1 credit = US$ 0.01. On free accounts Tripo keeps rights over the models: buy credits before using one in a game you sell. Check the current terms on their site.'),
  },
}

export function CloudTab() {
  const q = useQuery({ queryKey: ['cloud3d'], queryFn: api.cloud3d })
  if (q.error) return <ErrorState error={q.error} retry={() => void q.refetch()} />
  if (!q.data) return <LoadingState />
  return (
    <div className="space-y-4">
      <p className="max-w-prose text-sm text-muted-foreground">
        {tr('Optional. Asset Forge generates 3D on your computer for free; with a key you can also use these services, paying them directly. The options appear in Generate › 3D, marked “Meshy / Tripo”.')}
      </p>
      {q.data.map((s) => <ServiceCard key={s.id} s={s} />)}
    </div>
  )
}

function ServiceCard({ s }: { s: CloudService }) {
  const qc = useQueryClient()
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const store = (next: CloudService) =>
    qc.setQueryData<CloudService[]>(['cloud3d'], (all) => all?.map((x) => (x.id === next.id ? next : x)))
  const run = async (what: () => Promise<CloudService>, done: string) => {
    setBusy(true)
    try {
      store(await what())
      setKey('')
      toast.success(done)
    } catch (err) {
      toast.error(String(err instanceof Error ? err.message : err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="rounded-lg border bg-card p-4" aria-label={s.title}>
      <h2 className="mb-1 flex flex-wrap items-center gap-2 text-sm font-medium">
        <Cloud className="size-4" /> {s.title}
        {s.available && !s.error && <Badge variant="secondary">{tr('Connected')}</Badge>}
        {s.balance != null && <span className="text-xs font-normal text-muted-foreground">{tr('{n} credits', { n: s.balance })}</span>}
        {s.plan && <span className="text-xs font-normal text-muted-foreground">{tr('plan: {plan}', { plan: s.plan })}</span>}
      </h2>
      <p className="max-w-prose text-xs text-muted-foreground">{ABOUT[s.id]?.does}</p>
      <p className="mt-1 max-w-prose text-xs text-muted-foreground">{ABOUT[s.id]?.terms}</p>
      {s.error && <p role="alert" className="mt-2 text-xs text-destructive">{s.error}</p>}
      {s.from_env ? (
        <p className="mt-3 text-xs text-muted-foreground">{tr('Using the key in the environment variable {name}.', { name: s.env })}</p>
      ) : (
        <form className="mt-3 flex max-w-xl items-center gap-2"
          onSubmit={(e) => { e.preventDefault(); void run(() => api.cloud3dSetKey(s.id, key), tr('Key verified and saved')) }}>
          <Input type="password" autoComplete="off" aria-label={tr('{service} API key', { service: s.title })} className="h-8"
            placeholder={s.key_saved ? tr('key saved — paste another to replace it') : `${s.key_prefix}…`} value={key} onChange={(e) => setKey(e.target.value)} />
          <Button size="sm" type="submit" disabled={busy || key.trim().length < 10}>{tr('Save')}</Button>
          {s.key_saved && (
            <Button size="sm" type="button" variant="ghost" disabled={busy} aria-label={tr('Remove the saved key')} title={tr('Remove the saved key')}
              onClick={() => void run(() => api.cloud3dDeleteKey(s.id), tr('Key removed'))}>
              <Trash2 />
            </Button>
          )}
        </form>
      )}
      <p className="mt-2 text-xs text-muted-foreground">
        <a href={s.key_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline underline-offset-2">{tr('Where to get the key')} <ExternalLink className="size-3" /></a>
        {' · '}{tr('It is stored in settings.json on this computer and only sent to {service}.', { service: s.title })}
      </p>
    </section>
  )
}
