import { useQueryClient } from '@tanstack/react-query'
import { CircleCheck, Pencil } from 'lucide-react'
import { motion } from 'motion/react'
import { useState } from 'react'
import { toast } from 'sonner'
import { errorMessage, keys, useAnswers, useJobActions } from '../../hooks/useJobs'
import { api } from '../../lib/api'
import type { Answer, Job } from '../../lib/types'
import { cn } from '../../lib/utils'
import { Button } from '../ui/button'
import { EmptyState, ErrorState, Input, Skeleton, Textarea } from '../ui/misc'

const NO = "I don't have this."

function QuestionCard({
  answer,
  editable,
  index,
}: {
  answer: Answer
  editable: boolean
  index: number
}) {
  const client = useQueryClient()
  const [editing, setEditing] = useState(answer.answer === null)
  const [text, setText] = useState(answer.answer ?? '')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<string | null>(null)

  const save = async (value: string) => {
    if (!value.trim()) return
    setSaving(true)
    try {
      await api.answer(answer.id, value.trim())
      setEditing(false)
      setText(value.trim())
      setSaved(value.trim())
      await client.invalidateQueries({ queryKey: keys.answers(answer.job_id) })
    } catch (error) {
      toast.error(errorMessage(error))
    } finally {
      setSaving(false)
    }
  }

  const shown = saved ?? answer.answer
  const answered = shown !== null && !editing
  return (
    <motion.li
      layout
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.04 }}
      className={cn(
        'rounded-xl border p-4',
        answered ? 'border-ink-800 bg-ink-900/40' : 'border-cue-400/30 bg-ink-900/80',
      )}
    >
      <div className="flex items-start gap-3">
        {answered ? (
          <CircleCheck className="mt-0.5 size-4 shrink-0 text-accent" aria-label="Answered" />
        ) : (
          <span aria-hidden className="mt-1.5 size-2 shrink-0 rounded-full bg-cue-400" />
        )}
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-ink-50">{answer.question}</p>
          {(answer.why || answer.skill) && (
            <p className="mt-0.5 text-xs text-ink-400">
              {answer.skill && <span className="text-ink-300">{answer.skill}: </span>}
              {answer.why}
            </p>
          )}
          {answered ? (
            <div className="mt-2 flex items-start gap-2">
              <p className="flex-1 text-sm text-ink-200">{shown}</p>
              {editable && (
                <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
                  <Pencil aria-hidden /> Edit
                </Button>
              )}
            </div>
          ) : editable ? (
            <form
              className="mt-3 space-y-2"
              onSubmit={(e) => {
                e.preventDefault()
                void save(text)
              }}
            >
              <label htmlFor={`answer-${answer.id}`} className="sr-only">
                Your answer
              </label>
              <Textarea
                id={`answer-${answer.id}`}
                rows={2}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void save(text)
                }}
                placeholder="Answer with facts: what you did, with which tool, and any number."
              />
              <div className="flex flex-wrap justify-end gap-2">
                <Button size="sm" variant="ghost" disabled={saving} onClick={() => void save(NO)}>
                  I don't have this
                </Button>
                <Button
                  size="sm"
                  type="submit"
                  variant="primary"
                  loading={saving}
                  disabled={!text.trim()}
                >
                  Save answer
                </Button>
              </div>
            </form>
          ) : (
            <p className="mt-2 text-sm text-ink-500">Not answered.</p>
          )}
        </div>
      </div>
    </motion.li>
  )
}

export function Questions({ job }: { job: Job }) {
  const answers = useAnswers(job.id)
  const { continueRun } = useJobActions(job.id)
  const [note, setNote] = useState('')
  const editable = job.status === 'needs_input'

  if (answers.isPending) return <Skeleton className="h-32" />
  if (answers.isError) {
    return (
      <ErrorState message={errorMessage(answers.error)} onRetry={() => void answers.refetch()} />
    )
  }
  const open = answers.data.filter((a) => a.answer === null).length

  return (
    <div className="space-y-4">
      {answers.data.length === 0 ? (
        <EmptyState title="No questions">
          {editable
            ? 'The gap analysis has nothing to ask. Check the report, then continue.'
            : 'The agent asks questions after the gap analysis.'}
        </EmptyState>
      ) : (
        <ul className="space-y-3">
          {answers.data.map((a, i) => (
            <QuestionCard key={a.id} answer={a} editable={editable} index={i} />
          ))}
        </ul>
      )}
      {editable && (
        <form
          className="flex flex-col gap-3 rounded-xl border border-ink-800 bg-ink-950/40 p-4 sm:flex-row sm:items-end"
          onSubmit={(e) => {
            e.preventDefault()
            continueRun.mutate([note.trim() || undefined])
          }}
        >
          <div className="flex-1">
            <label htmlFor="continue-note" className="mb-1 block text-xs text-ink-400">
              Note for tailoring (optional)
            </label>
            <Input
              id="continue-note"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="For example: lead with the speech work"
            />
          </div>
          <Button
            type="submit"
            variant="primary"
            disabled={open > 0}
            loading={continueRun.isPending}
          >
            {open > 0 ? `${open} question${open === 1 ? '' : 's'} left` : 'Continue to tailoring'}
          </Button>
        </form>
      )}
    </div>
  )
}
