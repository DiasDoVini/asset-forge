import { useQuery } from '@tanstack/react-query'
import { toast } from 'sonner'
import { type Language, type LanguageInfo, tr } from '@/core/i18n'

async function request(init?: RequestInit): Promise<LanguageInfo> {
  const r = await fetch('/api/language', init)
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

/** Language of the UI and of server messages; the page reloads because module-level tables are already translated. */
export function LanguageSelect() {
  const { data } = useQuery({ queryKey: ['language'], queryFn: () => request() })
  const change = async (value: string) => {
    try {
      await request({ method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ language: value || null }) })
      window.location.reload()
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e))
    }
  }
  if (!data) return null
  return (
    <div className="space-y-1.5 text-sm">
      <select
        aria-label={tr('Language')} className="h-8 rounded-md border bg-background px-2" disabled={!!data.env}
        value={data.saved ?? ''} onChange={(e) => change(e.target.value)}
      >
        <option value="">{tr('Automatic (system language)')}</option>
        {(Object.entries(data.languages) as [Language, string][]).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select>
      <p className="text-xs text-muted-foreground">
        {data.env ? tr('Set by the FORGE_LANG environment variable.') : tr('Language of the interface and of server messages. Changing it reloads the page.')}
      </p>
    </div>
  )
}
