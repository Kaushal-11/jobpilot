import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, LoaderCircle, Send, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { errorMessage } from '../../hooks/useJobs'
import { api } from '../../lib/api'
import { chatKey, fieldLabel, getField, wordDiff } from '../../lib/cvEditor'
import type { CvChatEdit, CvChatMessage, CvContent } from '../../lib/types'
import { cn } from '../../lib/utils'
import { Button } from '../ui/button'
import { ErrorState, Skeleton, Textarea } from '../ui/misc'
import { DiffText } from './DiffText'

function EditCard({
  edit,
  content,
  onApply,
  onDismiss,
}: {
  edit: CvChatEdit
  content: CvContent
  onApply: () => void
  onDismiss: () => void
}) {
  const current = getField(content, edit.field)
  const label = current === undefined ? edit.field : fieldLabel(content, edit.field)
  return (
    <li
      className={cn(
        'rounded-lg border p-2.5',
        edit.status === 'proposed' ? 'border-ink-700 bg-ink-950/50' : 'border-ink-800 opacity-60',
      )}
      data-edit
    >
      <p className="mb-1 font-mono text-[11px] text-ink-500">{label}</p>
      <DiffText chunks={wordDiff(current ?? '', edit.text)} />
      {edit.why && <p className="mt-1 text-[11px] text-ink-400">{edit.why}</p>}
      <div className="mt-2 flex items-center gap-1.5">
        {edit.status === 'proposed' ? (
          <>
            <Button
              size="sm"
              variant="primary"
              className="h-7"
              onClick={onApply}
              disabled={current === undefined}
              aria-label={`Apply the edit to ${label}`}
            >
              <Check aria-hidden /> Apply
            </Button>
            <Button size="sm" variant="ghost" className="h-7" onClick={onDismiss}>
              <X aria-hidden /> Dismiss
            </Button>
          </>
        ) : (
          <span className="text-[11px] text-ink-500">
            {edit.status === 'applied' ? 'Applied to the draft' : 'Dismissed'}
          </span>
        )}
      </div>
    </li>
  )
}

/** Ask for changes in words. Claude answers and proposes edits; each is applied to the
 *  unsaved draft only when you click Apply. */
export function CvChat({
  jobId,
  content,
  onApply,
}: {
  jobId: number
  content: CvContent
  onApply: (field: string, text: string) => void
}) {
  const client = useQueryClient()
  const chat = useQuery({ queryKey: chatKey(jobId), queryFn: () => api.cvChat(jobId) })
  const [message, setMessage] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const setMessages = (fn: (old: CvChatMessage[]) => CvChatMessage[]) =>
    client.setQueryData<CvChatMessage[]>(chatKey(jobId), (old) => fn(old ?? []))

  const send = useMutation({
    mutationFn: (text: string) => api.sendCvChat(jobId, text, content),
    onSuccess: () => {
      setMessage('')
      void client.invalidateQueries({ queryKey: chatKey(jobId) })
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const mark = useMutation({
    mutationFn: (v: { id: number; index: number; status: 'applied' | 'dismissed' }) =>
      api.markCvEdit(jobId, v.id, v.index, v.status),
    onSuccess: (row) => setMessages((old) => old.map((m) => (m.id === row.id ? row : m))),
    onError: (e) => toast.error(errorMessage(e)),
  })
  const clear = useMutation({
    mutationFn: () => api.clearCvChat(jobId),
    onSuccess: () => setMessages(() => []),
    onError: (e) => toast.error(errorMessage(e)),
  })

  const count = chat.data?.length ?? 0
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'nearest' })
  }, [count, send.isPending])

  const submit = () => {
    if (message.trim() && !send.isPending) send.mutate(message.trim())
  }

  return (
    <div className="flex h-[70vh] min-h-[28rem] flex-col rounded-xl border border-ink-800 bg-ink-950/40">
      <div className="flex items-center justify-between border-b border-ink-800 px-3 py-2">
        <p className="text-xs text-ink-400">Edits apply to the draft. Save to compile them.</p>
        {count > 0 && (
          <button
            type="button"
            onClick={() => clear.mutate()}
            className="inline-flex items-center gap-1 rounded px-1 text-[11px] text-ink-500 hover:text-rose-300 focus-visible:outline-2 focus-visible:outline-accent"
          >
            <Trash2 className="size-3" aria-hidden /> Clear chat
          </button>
        )}
      </div>
      <div className="flex-1 space-y-3 overflow-y-auto p-3" aria-live="polite">
        {chat.isPending && <Skeleton className="h-16" />}
        {chat.isError && <ErrorState message={errorMessage(chat.error)} />}
        {chat.data?.length === 0 && (
          <p className="px-2 py-8 text-center text-sm text-ink-500">
            Ask for a change, for example "put the speech work first" or "make the project bullets
            about RAG".
          </p>
        )}
        {chat.data?.map((m) =>
          m.role === 'user' ? (
            <p
              key={m.id}
              className="ml-8 rounded-xl rounded-br-sm bg-ink-800 px-3 py-2 text-sm text-ink-100"
            >
              {m.text}
            </p>
          ) : (
            <div key={m.id} className="mr-4 space-y-2">
              <p className="text-sm leading-relaxed text-ink-200">{m.text}</p>
              {m.edits.length > 0 && (
                <ul className="space-y-2">
                  {m.edits.map((edit, index) => (
                    <EditCard
                      key={index}
                      edit={edit}
                      content={content}
                      onApply={() => {
                        onApply(edit.field, edit.text)
                        mark.mutate({ id: m.id, index, status: 'applied' })
                      }}
                      onDismiss={() => mark.mutate({ id: m.id, index, status: 'dismissed' })}
                    />
                  ))}
                </ul>
              )}
            </div>
          ),
        )}
        {send.isPending && (
          <p className="flex items-center gap-2 text-xs text-ink-400" role="status">
            <LoaderCircle className="size-3.5 animate-spin" aria-hidden /> Claude is reading your
            CV.
          </p>
        )}
        <div ref={end} />
      </div>
      <form
        className="flex items-end gap-2 border-t border-ink-800 p-2"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <Textarea
          aria-label="Message to the CV assistant"
          rows={2}
          value={message}
          maxLength={2000}
          onChange={(e) => setMessage(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit()
            }
          }}
          placeholder="What should change? Enter sends, Shift+Enter for a new line"
        />
        <Button
          type="submit"
          variant="primary"
          size="icon"
          className="size-9"
          aria-label="Send"
          disabled={!message.trim() || send.isPending}
        >
          <Send aria-hidden />
        </Button>
      </form>
    </div>
  )
}
