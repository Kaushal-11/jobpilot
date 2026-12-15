import { ExternalLink } from 'lucide-react'
import { useState } from 'react'
import { useJobActions } from '../../hooks/useJobs'
import { MIN_JD_CHARS } from '../../lib/input'
import type { Job } from '../../lib/types'
import { Button } from '../ui/button'
import { Panel, PanelTitle, Textarea } from '../ui/misc'

export function PasteJd({ job }: { job: Job }) {
  const [text, setText] = useState('')
  const { pasteJd } = useJobActions(job.id)
  const length = text.trim().length
  return (
    <Panel className="border-cue-400/30">
      <PanelTitle>The agent needs the job description</PanelTitle>
      <p className="mb-3 text-sm text-ink-300">
        The page could not be read (a login wall or a script-only page). Open it, copy the whole job
        description and paste it here.
      </p>
      {job.url && (
        <a
          href={job.url}
          target="_blank"
          rel="noreferrer"
          className="mb-3 inline-flex items-center gap-1.5 text-sm text-accent hover:underline"
        >
          Open the job page <ExternalLink className="size-3.5" aria-hidden />
        </a>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault()
          pasteJd.mutate([text.trim()])
        }}
      >
        <label htmlFor="jd-paste" className="sr-only">
          Job description
        </label>
        <Textarea
          id="jd-paste"
          rows={10}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Paste the full job description…"
        />
        <div className="mt-3 flex items-center justify-between gap-3">
          <span className="font-mono text-xs text-ink-500 tabular-nums">
            {length.toLocaleString()} characters
            {length > 0 && length < MIN_JD_CHARS && ` (at least ${MIN_JD_CHARS})`}
          </span>
          <Button
            type="submit"
            variant="primary"
            disabled={length < MIN_JD_CHARS}
            loading={pasteJd.isPending}
          >
            Continue with this JD
          </Button>
        </div>
      </form>
    </Panel>
  )
}
