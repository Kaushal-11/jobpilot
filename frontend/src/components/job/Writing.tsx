import { useQueryClient } from '@tanstack/react-query'
import { Mail, Send } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { errorMessage, keys, useDrafts } from '../../hooks/useJobs'
import { api } from '../../lib/api'
import type { Draft, Job } from '../../lib/types'
import { CopyButton } from '../CopyButton'
import { Button } from '../ui/button'
import {
  Badge,
  EmptyState,
  ErrorState,
  Input,
  Panel,
  PanelTitle,
  Skeleton,
  Textarea,
} from '../ui/misc'

const words = (text: string) => text.split(/\s+/).filter(Boolean).length

function Counter({ value, max, unit }: { value: number; max: number; unit: string }) {
  return (
    <span className={value >= max ? 'text-rose-300' : 'text-ink-500'}>
      {value} / {max} {unit}
    </span>
  )
}

const STATUS_TONE = {
  created: 'accent',
  pending: 'warn',
  failed: 'danger',
  text: 'neutral',
} as const
const STATUS_TEXT = {
  created: 'Gmail draft created',
  pending: 'Gmail draft pending',
  failed: 'Gmail draft failed',
  text: 'Text only',
} as const

function EditableText({
  initial,
  rows,
  label,
  onSave,
  meter,
}: {
  initial: string
  rows: number
  label: string
  onSave: (text: string) => Promise<unknown>
  meter: (text: string) => ReactNode
}) {
  const [text, setText] = useState(initial)
  const [saving, setSaving] = useState(false)
  const dirty = text !== initial
  return (
    <div className="space-y-2">
      <Textarea
        aria-label={label}
        rows={rows}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="font-mono tabular-nums">{meter(text)}</span>
        <div className="ml-auto flex gap-1">
          <CopyButton text={text} />
          {dirty && (
            <>
              <Button size="sm" variant="ghost" onClick={() => setText(initial)}>
                Undo
              </Button>
              <Button
                size="sm"
                variant="primary"
                loading={saving}
                onClick={() => {
                  setSaving(true)
                  onSave(text)
                    .then(() => toast.success('Saved.'))
                    .catch((error: unknown) => toast.error(errorMessage(error)))
                    .finally(() => setSaving(false))
                }}
              >
                Save
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function EmailDraft({ draft }: { draft: Draft }) {
  const client = useQueryClient()
  const [recipient, setRecipient] = useState(draft.recipient ?? '')
  const [subject, setSubject] = useState(draft.subject ?? '')
  const [busy, setBusy] = useState(false)
  const refresh = () => client.invalidateQueries({ queryKey: keys.drafts(draft.job_id) })

  const createGmail = async () => {
    setBusy(true)
    try {
      if (recipient !== (draft.recipient ?? '') || subject !== (draft.subject ?? '')) {
        await api.editDraft(draft.id, { recipient: recipient || undefined, subject })
      }
      const result = await api.gmailDraft(draft.id)
      if (result.status === 'created') toast.success('Gmail draft created. Nothing was sent.')
      else toast.warning(result.status_message ?? 'The Gmail draft was not created.')
      await refresh()
    } catch (error) {
      toast.error(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel>
      <PanelTitle
        aside={<Badge tone={STATUS_TONE[draft.status]}>{STATUS_TEXT[draft.status]}</Badge>}
      >
        Cold email
      </PanelTitle>
      <div className="grid gap-3 sm:grid-cols-[5rem_1fr] sm:items-center">
        <label htmlFor={`to-${draft.id}`} className="text-xs text-ink-400">
          To
        </label>
        <Input
          id={`to-${draft.id}`}
          type="email"
          value={recipient}
          onChange={(e) => setRecipient(e.target.value)}
          placeholder="No verified address found: add one"
        />
        <label htmlFor={`subject-${draft.id}`} className="text-xs text-ink-400">
          Subject
        </label>
        <Input
          id={`subject-${draft.id}`}
          value={subject}
          onChange={(e) => setSubject(e.target.value)}
        />
      </div>
      <div className="mt-3">
        <EditableText
          label="Email body"
          rows={9}
          initial={draft.body}
          onSave={(body) => api.editDraft(draft.id, { body, subject }).then(refresh)}
          meter={(t) => <Counter value={words(t)} max={110} unit="words" />}
        />
      </div>
      {draft.status_message && <p className="mt-2 text-xs text-ink-400">{draft.status_message}</p>}
      <div className="mt-4 flex justify-end">
        <Button
          variant="secondary"
          loading={busy}
          disabled={!recipient.includes('@')}
          onClick={() => void createGmail()}
        >
          <Mail aria-hidden />{' '}
          {draft.status === 'created' ? 'Create Gmail draft again' : 'Create Gmail draft'}
        </Button>
      </div>
    </Panel>
  )
}

function NoteDraft({ draft }: { draft: Draft }) {
  const client = useQueryClient()
  return (
    <Panel className="p-4">
      <div className="mb-2 flex items-center gap-2">
        <Send className="size-3.5 text-ink-400" aria-hidden />
        <a
          href={draft.recipient ?? undefined}
          target="_blank"
          rel="noreferrer"
          className="truncate text-sm text-accent hover:underline"
        >
          {draft.recipient?.replace('https://www.linkedin.com/in/', 'in/')}
        </a>
      </div>
      <EditableText
        label="LinkedIn note"
        rows={4}
        initial={draft.body}
        onSave={(body) =>
          api
            .editDraft(draft.id, { body })
            .then(() => client.invalidateQueries({ queryKey: keys.drafts(draft.job_id) }))
        }
        meter={(t) => <Counter value={t.length} max={280} unit="characters" />}
      />
    </Panel>
  )
}

export function Writing({ job }: { job: Job }) {
  const drafts = useDrafts(job.id)
  const client = useQueryClient()
  const email = drafts.data?.find((d) => d.kind === 'email')
  const notes = drafts.data?.filter((d) => d.kind === 'linkedin_note') ?? []

  return (
    <div className="space-y-6">
      {job.cover_letter ? (
        <Panel>
          <PanelTitle>Cover letter</PanelTitle>
          <EditableText
            label="Cover letter"
            rows={16}
            initial={job.cover_letter}
            onSave={(text) =>
              api
                .updateJob(job.id, { cover_letter: text })
                .then(() => client.invalidateQueries({ queryKey: keys.job(job.id) }))
            }
            meter={(t) => <Counter value={words(t)} max={300} unit="words" />}
          />
        </Panel>
      ) : (
        job.cover_letter_required === false && (
          <p className="text-sm text-ink-500">This job does not ask for a cover letter.</p>
        )
      )}

      {drafts.isPending && <Skeleton className="h-48" />}
      {drafts.isError && (
        <ErrorState message={errorMessage(drafts.error)} onRetry={() => void drafts.refetch()} />
      )}
      {drafts.data && !email && notes.length === 0 && (
        <EmptyState title="No drafts yet">
          The email and LinkedIn notes come after tailoring.
        </EmptyState>
      )}
      {email && <EmailDraft key={email.updated_at} draft={email} />}
      {notes.length > 0 && (
        <div>
          <h2 className="mb-3 font-mono text-xs tracking-[0.18em] text-ink-400 uppercase">
            LinkedIn notes
          </h2>
          <div className="grid gap-3 lg:grid-cols-2">
            {notes.map((n) => (
              <NoteDraft key={`${n.id}-${n.updated_at}`} draft={n} />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
