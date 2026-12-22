// Options › AI assistant: Claude credential and default provider/model of the AI Assistant (jobs) and of the chat.
import { useState, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, KeyRound, MessagesSquare, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { api, type AIInfo, type AIRole } from '../api'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { ModelPicker } from '../components/ModelPicker'
import { LoadingState } from '../components/PageState'
import { tr } from '@/core/i18n'

export function AITab() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['ai'], queryFn: api.ai })
  const d = q.data
  if (!d) return <LoadingState />
  const save = async (role: 'assistant' | 'chat', v: { provider: string; model: string; effort: string }) => {
    try {
      qc.setQueryData(['ai'], await api.aiSetRole(role, v))
      toast.success(tr('Saved'))
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e))
    }
  }
  return (
    <div className="space-y-4">
      <ClaudeKey d={d} />
      <RoleCard
        icon={<Bot className="size-4" />}
        title={tr('AI Assistant (failed jobs)')}
        description={tr('Reads the error, the log, the workflow rejected by ComfyUI and the instance state, explains the cause and proposes a fix you apply with one click (“Diagnose with AI” button on failed jobs).')}
        role={d.assistant}
        info={d}
        onSave={(v) => save('assistant', v)}
      />
      <RoleCard
        icon={<MessagesSquare className="size-4" />}
        title={tr('Project chat (default)')}
        description={tr('Model used in new conversations in each project\'s Chat tab; can be changed per conversation. Claude uses the tools better; local models work offline (prefer one with tools, like Qwen3.8).')}
        role={d.chat}
        info={d}
        onSave={(v) => save('chat', v)}
      />
    </div>
  )
}

function RoleCard({ icon, title, description, role, info, onSave }: {
  icon: ReactNode
  title: string
  description: string
  role: AIRole
  info: AIInfo
  onSave: (v: { provider: string; model: string; effort: string }) => void
}) {
  return (
    <section className="rounded-lg border bg-card p-4">
      <h2 className="mb-1 flex items-center gap-2 text-sm font-medium">{icon} {title}</h2>
      <p className="mb-3 max-w-prose text-xs text-muted-foreground">{description}</p>
      <ModelPicker
        info={info}
        allowAuto
        value={{ provider: role.configured === 'auto' ? 'auto' : role.provider, model: role.model, effort: role.effort }}
        onChange={(v) => onSave(v)}
      />
      {role.configured === 'auto' && (
        <p className="mt-2 text-xs text-muted-foreground">{tr('Automatic: uses Claude when there is a credential, otherwise the local model (now: {provider}).', { provider: role.provider === 'claude' ? 'Claude' : 'local' })}</p>
      )}
    </section>
  )
}

function ClaudeKey({ d }: { d: AIInfo }) {
  const qc = useQueryClient()
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  return (
    <section className="rounded-lg border bg-card p-4">
      <h2 className="mb-1 flex items-center gap-2 text-sm font-medium"><KeyRound className="size-4" />{' '}{tr('Claude (Anthropic API)')}</h2>
      <p className="mb-3 text-xs text-muted-foreground">
        {tr('{value} The key is stored in', { value: d.claude.available ? tr('Available ({detail}).', { detail: d.claude.detail }) : tr('No credential.') })}{' '}<code>settings.json</code>{' '}{tr('next to the projects folder, on this machine only. Also supported:')}{' '}<code>{tr('ANTHROPIC_API_KEY')}</code> e <code>{tr('ant auth login')}</code>.
      </p>
      <form
        className="flex max-w-xl items-center gap-2"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          try {
            qc.setQueryData(['ai'], await api.aiSetKey(key))
            setKey('')
            toast.success(tr('Key verified and saved'))
          } catch (err) {
            toast.error(String(err instanceof Error ? err.message : err))
          } finally {
            setBusy(false)
          }
        }}
      >
        <Input type="password" autoComplete="off" placeholder={d.claude.key_saved ? tr('key saved — paste another to replace it') : 'sk-ant-…'} value={key} onChange={(e) => setKey(e.target.value)} className="h-8" />
        <Button size="sm" type="submit" disabled={busy || key.trim().length < 10}>{tr('Save')}</Button>
        {d.claude.key_saved && (
          <Button size="sm" type="button" variant="ghost" aria-label={tr('Remove the saved key')} title={tr('Remove the saved key')}
            onClick={async () => { qc.setQueryData(['ai'], await api.aiDeleteKey()); toast.success(tr('Key removed')) }}>
            <Trash2 />
          </Button>
        )}
      </form>
    </section>
  )
}
