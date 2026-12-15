import { Check } from 'lucide-react'
import { AGENT_STEPS, WAITING_ON_YOU } from '../../lib/status'
import { TRACK, trackPosition } from '../../lib/track'
import type { JobStatus } from '../../lib/types'
import { cn } from '../../lib/utils'

export function StepTrack({ status }: { status: JobStatus }) {
  const position = trackPosition(status)
  const waiting = WAITING_ON_YOU.has(status)
  const working = AGENT_STEPS.has(status)
  const off = status === 'skipped' || status === 'error'
  return (
    <ol
      aria-label="Progress"
      className={cn('flex min-w-[36rem] items-center', off && 'opacity-50 grayscale')}
    >
      {TRACK.map((step, i) => {
        const done = i < position
        const current = i === position
        return (
          <li key={step.label} className="flex flex-1 items-center last:flex-none">
            <span
              aria-current={current ? 'step' : undefined}
              className="flex items-center gap-2"
              title={step.label}
            >
              <span
                className={cn(
                  'grid size-5 shrink-0 place-items-center rounded-full border text-[10px]',
                  done && 'border-accent bg-accent text-ink-950',
                  current &&
                    (waiting
                      ? 'border-cue-400 bg-cue-400/15 text-cue-300 shadow-[0_0_14px_-2px] shadow-cue-400/60'
                      : 'border-accent text-accent'),
                  !done && !current && 'border-ink-700 text-ink-600',
                )}
              >
                {done ? (
                  <Check className="size-3" strokeWidth={3} aria-hidden />
                ) : current && working ? (
                  <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-accent" />
                ) : (
                  <span aria-hidden className="size-1 rounded-full bg-current" />
                )}
              </span>
              <span
                className={cn(
                  'legend whitespace-nowrap !tracking-[0.14em]',
                  done && '!text-ink-300',
                  current && (waiting ? '!text-cue-300' : '!text-accent'),
                )}
              >
                {step.label}
              </span>
            </span>
            {i < TRACK.length - 1 && (
              <span
                aria-hidden
                className={cn('mx-2 h-px flex-1', done ? 'bg-accent/60' : 'bg-ink-800')}
              />
            )}
          </li>
        )
      })}
    </ol>
  )
}
