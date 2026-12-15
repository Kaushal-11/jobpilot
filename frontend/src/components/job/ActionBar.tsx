import { Check, Play, RotateCcw, SkipForward, Undo2 } from 'lucide-react'
import { useState } from 'react'
import { useJobActions } from '../../hooks/useJobs'
import { jobActions } from '../../lib/status'
import type { Job, RerunStep } from '../../lib/types'
import { Button } from '../ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog'

const RERUN_STEPS: { step: RerunStep; title: string; detail: string }[] = [
  {
    step: 'gap_analysis',
    title: 'Gap analysis',
    detail:
      'Compare the JD with your facts again. Your answers are kept; you may get new questions.',
  },
  {
    step: 'tailor',
    title: 'Tailoring',
    detail: 'Rewrite the CV and cover letter, then find contacts and write the drafts again.',
  },
  {
    step: 'contacts',
    title: 'Contacts and drafts',
    detail: 'Search contacts and write the email and notes again. Hunter results are reused.',
  },
]

export function ActionBar({ job }: { job: Job }) {
  const allowed = jobActions(job.status)
  const actions = useJobActions(job.id)
  const [rerunOpen, setRerunOpen] = useState(false)

  return (
    <div className="flex flex-wrap items-center gap-2">
      {allowed.review && (
        <>
          <Button
            variant="primary"
            loading={actions.approve.isPending}
            onClick={() => actions.approve.mutate([])}
          >
            <Check aria-hidden /> Approve
          </Button>
          <Button onClick={() => setRerunOpen(true)}>
            <RotateCcw aria-hidden /> Rerun step
          </Button>
        </>
      )}
      {allowed.run && (
        <Button
          variant={job.status === 'new' || job.status === 'error' ? 'primary' : 'secondary'}
          loading={actions.run.isPending}
          onClick={() => actions.run.mutate([])}
        >
          <Play aria-hidden /> {allowed.runLabel}
        </Button>
      )}
      {allowed.restore && (
        <Button loading={actions.restore.isPending} onClick={() => actions.restore.mutate([])}>
          <Undo2 aria-hidden /> Restore
        </Button>
      )}
      {allowed.skip && (
        <Button
          variant="ghost"
          loading={actions.skip.isPending}
          onClick={() => actions.skip.mutate([])}
        >
          <SkipForward aria-hidden /> Skip
        </Button>
      )}

      <Dialog open={rerunOpen} onOpenChange={setRerunOpen}>
        <DialogContent className="p-5">
          <DialogTitle>Rerun a step</DialogTitle>
          <DialogDescription className="mt-1">
            The agent starts again from the step you pick and runs every step after it.
          </DialogDescription>
          <ul className="mt-4 space-y-2">
            {RERUN_STEPS.map(({ step, title, detail }) => (
              <li key={step}>
                <button
                  type="button"
                  onClick={() => {
                    actions.rerun.mutate([step])
                    setRerunOpen(false)
                  }}
                  className="w-full rounded-xl border border-ink-800 bg-ink-950/40 p-3 text-left transition-colors hover:border-accent/50 hover:bg-ink-850 focus-visible:outline-2 focus-visible:outline-accent"
                >
                  <span className="block text-sm font-medium text-ink-50">{title}</span>
                  <span className="mt-0.5 block text-xs text-ink-400">{detail}</span>
                </button>
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>
    </div>
  )
}
