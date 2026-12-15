import { useMutation } from '@tanstack/react-query'
import { CircleAlert, LoaderCircle, Wand2 } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from '../../hooks/useJobs'
import { api } from '../../lib/api'
import { QUICK_REWRITES, wordDiff } from '../../lib/cvEditor'
import type { CvContent } from '../../lib/types'
import { Button } from '../ui/button'
import { Input } from '../ui/misc'
import { DiffText } from './DiffText'

/** "Rewrite this": an instruction in, up to three checked options out. Nothing changes
 *  until one is picked. */
export function RewritePanel({
  jobId,
  fieldKey,
  current,
  content,
  onPick,
}: {
  jobId: number
  fieldKey: string
  current: string
  content: CvContent
  onPick: (text: string) => void
}) {
  const [instruction, setInstruction] = useState('')
  const rewrite = useMutation({
    mutationFn: (text: string) => api.rewriteCv(jobId, fieldKey, text, content),
  })
  const ask = (text: string) => {
    setInstruction(text)
    rewrite.mutate(text)
  }

  return (
    <div className="mt-2 rounded-lg border border-accent/25 bg-accent/[0.04] p-3">
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          rewrite.mutate(instruction)
        }}
      >
        <Input
          aria-label="Rewrite instruction"
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          placeholder="How should it change? e.g. mention PyTorch first"
          maxLength={500}
          autoFocus
        />
        <Button type="submit" size="sm" variant="primary" loading={rewrite.isPending}>
          <Wand2 aria-hidden /> Suggest
        </Button>
      </form>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {QUICK_REWRITES.map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => ask(q)}
            disabled={rewrite.isPending}
            className="rounded-full border border-ink-700 px-2.5 py-0.5 text-[11px] text-ink-300 transition-colors hover:border-accent/50 hover:text-accent focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>
      {rewrite.isPending && (
        <p className="mt-3 flex items-center gap-2 text-xs text-ink-400" role="status">
          <LoaderCircle className="size-3.5 animate-spin" aria-hidden /> Claude is writing options.
          This takes a few seconds.
        </p>
      )}
      {rewrite.isError && (
        <p role="alert" className="mt-3 flex items-center gap-2 text-xs text-rose-300">
          <CircleAlert className="size-3.5" aria-hidden /> {errorMessage(rewrite.error)}
        </p>
      )}
      {rewrite.data && rewrite.data.options.length === 0 && (
        <p className="mt-3 text-xs text-ink-400">
          No option passed the fact check. Try another instruction.
        </p>
      )}
      {rewrite.data && rewrite.data.options.length > 0 && (
        <ul className="mt-3 space-y-2">
          {rewrite.data.options.map((option, n) => (
            <li
              key={option.text}
              className="rounded-lg border border-ink-800 bg-ink-950/50 p-2.5"
              data-option
            >
              <DiffText chunks={wordDiff(current, option.text)} />
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]">
                {option.check.words !== null && (
                  <span className="font-mono text-ink-500">{option.check.words} words</span>
                )}
                {option.note && <span className="text-ink-400">{option.note}</span>}
                {option.check.issues.map((i) => (
                  <span
                    key={i.message}
                    className={i.severity === 'error' ? 'text-rose-300' : 'text-amber-300/90'}
                  >
                    {i.message}
                  </span>
                ))}
                <Button
                  size="sm"
                  className="ml-auto h-7"
                  onClick={() => onPick(option.text)}
                  aria-label={`Use option ${n + 1}`}
                >
                  Use this
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
