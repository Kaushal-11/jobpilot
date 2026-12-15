import { motion } from 'motion/react'
import { AGENT_STEPS, BOARD_COLUMNS, WAITING_ON_YOU } from '../lib/status'
import type { Job } from '../lib/types'
import { cn } from '../lib/utils'

/** The pipeline as a route: one waypoint per board column, with its job count.
 *  Waypoints with a job waiting on you glow cyan; a moving dash shows the agent at work. */
export function FlightPath({
  groups,
  onSelect,
}: {
  groups: Record<string, Job[]>
  onSelect: (columnId: string) => void
}) {
  const working = BOARD_COLUMNS.some((c) => groups[c.id]?.some((j) => AGENT_STEPS.has(j.status)))
  return (
    <nav aria-label="Pipeline stages" className="relative mb-6 overflow-x-auto pb-1">
      <ol className="relative flex min-w-[40rem] items-start justify-between px-2">
        <div
          aria-hidden
          className="absolute inset-x-8 top-[15px] h-px bg-gradient-to-r from-ink-700 via-ink-600 to-ink-700"
        />
        {working && (
          <motion.div
            aria-hidden
            className="absolute top-[14px] h-[3px] w-16 rounded-full bg-gradient-to-r from-transparent via-accent to-transparent"
            initial={{ left: '4%' }}
            animate={{ left: ['4%', '88%'] }}
            transition={{ duration: 4.5, repeat: Infinity, ease: 'easeInOut' }}
          />
        )}
        {BOARD_COLUMNS.map((column, index) => {
          const jobs = groups[column.id] ?? []
          const waiting = jobs.filter((j) => WAITING_ON_YOU.has(j.status)).length
          const busy = jobs.some((j) => AGENT_STEPS.has(j.status))
          return (
            <li key={column.id} className="relative flex flex-col items-center">
              <button
                type="button"
                onClick={() => onSelect(column.id)}
                aria-label={`${column.title}: ${jobs.length} jobs${waiting ? `, ${waiting} waiting on you` : ''}`}
                className="group flex flex-col items-center gap-2 rounded-lg px-2 focus-visible:outline-2 focus-visible:outline-accent"
              >
                <span
                  className={cn(
                    'relative grid size-[31px] place-items-center rounded-full border bg-ink-950 font-mono text-[11px] tabular-nums transition-colors',
                    waiting
                      ? 'border-cue-400 text-cue-300 shadow-[0_0_18px_-2px] shadow-cue-400/50'
                      : jobs.length
                        ? 'border-ink-500 text-ink-100 group-hover:border-accent'
                        : 'border-ink-700 text-ink-600 group-hover:border-ink-500',
                  )}
                >
                  {jobs.length}
                  {busy && (
                    <span
                      aria-hidden
                      className="absolute -top-0.5 -right-0.5 size-2 animate-pulse rounded-full bg-accent"
                    />
                  )}
                </span>
                <span className="legend group-hover:text-ink-200">
                  <span className="text-ink-600">{String(index + 1).padStart(2, '0')} </span>
                  {column.title}
                </span>
              </button>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
