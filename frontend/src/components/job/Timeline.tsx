import { AnimatePresence, motion } from 'motion/react'
import { useEvents } from '../../hooks/useJobs'
import { STATUS_LABEL, WAITING_ON_YOU } from '../../lib/status'
import type { JobEvent } from '../../lib/types'
import { cn, formatDateTime, formatTime } from '../../lib/utils'
import { ErrorState, Skeleton } from '../ui/misc'

function dotClass(event: JobEvent): string {
  if (event.to_status === 'error') return 'bg-rose-500'
  if (WAITING_ON_YOU.has(event.to_status)) return 'bg-cue-400'
  if (event.to_status === 'done') return 'bg-accent'
  return 'bg-ink-500'
}

/** The agent's timeline, newest at the top. Live: the event stream refreshes it. */
export function Timeline({ jobId }: { jobId: number }) {
  const events = useEvents(jobId)
  if (events.isPending) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-10" />
        <Skeleton className="h-10" />
        <Skeleton className="h-10 opacity-60" />
      </div>
    )
  }
  if (events.isError) {
    return (
      <ErrorState message="Could not load the timeline." onRetry={() => void events.refetch()} />
    )
  }
  const list = [...events.data].reverse()
  return (
    <ol
      aria-label="Agent timeline"
      className="relative space-y-4 before:absolute before:top-2 before:bottom-2 before:left-[5px] before:w-px before:bg-ink-800"
    >
      <AnimatePresence initial={false}>
        {list.map((event, i) => (
          <motion.li
            key={event.id}
            layout
            initial={{ opacity: 0, x: -6 }}
            animate={{ opacity: 1, x: 0 }}
            className="relative pl-6"
          >
            <span
              aria-hidden
              className={cn(
                'absolute top-1.5 left-0 size-[11px] rounded-full border-2 border-ink-950',
                dotClass(event),
                i === 0 && 'ring-4 ring-ink-800',
              )}
            />
            <div className="flex items-baseline gap-2">
              <span className="text-sm font-medium text-ink-100">
                {event.from_status === event.to_status
                  ? (event.step ?? 'Update')
                  : STATUS_LABEL[event.to_status]}
              </span>
              {event.step && event.from_status !== event.to_status && (
                <span className="font-mono text-[10px] text-ink-500">{event.step}</span>
              )}
              <time
                dateTime={event.created_at}
                title={formatDateTime(event.created_at)}
                className="ml-auto shrink-0 font-mono text-[11px] text-ink-500 tabular-nums"
              >
                {formatTime(event.created_at)}
              </time>
            </div>
            {event.message && (
              <p className="mt-0.5 text-xs leading-relaxed break-words text-ink-400">
                {event.message}
              </p>
            )}
          </motion.li>
        ))}
      </AnimatePresence>
    </ol>
  )
}
