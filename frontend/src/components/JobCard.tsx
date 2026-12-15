import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Play, RotateCcw, SkipForward } from 'lucide-react'
import { motion } from 'motion/react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { errorMessage, keys } from '../hooks/useJobs'
import { api } from '../lib/api'
import { fitLine, flightNumber, listingLine, sourceOf } from '../lib/board'
import {
  AGENT_STEPS,
  isFilteredOut,
  jobCompany,
  jobTitle,
  STATUS_LABEL,
  WAITING_ON_YOU,
} from '../lib/status'
import type { Job } from '../lib/types'
import { cn, timeAgo } from '../lib/utils'
import { ScoreRing } from './ScoreRing'

export function LanguageFlag({ language }: { language: Job['language'] }) {
  if (!language) return null
  return (
    <span
      title={language === 'de' ? 'German job description' : 'English job description'}
      className="rounded border border-ink-700 px-1 font-mono text-[10px] font-semibold tracking-wider text-ink-300 uppercase"
    >
      {language === 'de' ? '🇩🇪 DE' : '🇬🇧 EN'}
    </span>
  )
}

/** Start and Skip for new jobs, right on the card. Skip can be undone from the toast. */
function useQuickActions(job: Job) {
  const client = useQueryClient()
  const refresh = () => void client.invalidateQueries({ queryKey: keys.jobs })
  const start = useMutation({
    mutationFn: () => api.run(job.id),
    onSuccess: () => {
      toast.success(`Started ${flightNumber(job.id)}. The agent is reading it.`)
      refresh()
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const skip = useMutation({
    mutationFn: () => api.transition(job.id, 'skipped', 'Skipped from the board.'),
    onSuccess: () => {
      refresh()
      toast(`Skipped ${flightNumber(job.id)}`, {
        description: jobTitle(job),
        action: {
          label: 'Undo',
          onClick: () =>
            void api
              .transition(job.id, 'new', 'Skip undone.')
              .then(refresh)
              .catch((e: unknown) => toast.error(errorMessage(e))),
        },
      })
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const restore = useMutation({
    mutationFn: () => api.transition(job.id, 'new', 'Restored from Filtered out.'),
    onSuccess: () => {
      refresh()
      toast.success(`Restored ${flightNumber(job.id)}. The filter will leave it alone.`)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  return { start, skip, restore }
}

/** A job as a boarding pass: the pass on the left, a torn-off stub with number,
 *  score, source and language on the right. */
export function JobCard({ job }: { job: Job }) {
  const source = sourceOf(job)
  const where = listingLine(job)
  const waiting = WAITING_ON_YOU.has(job.status)
  const working = AGENT_STEPS.has(job.status)
  const triage = job.status === 'new'
  const filtered = isFilteredOut(job)
  const fit = fitLine(job)
  const { start, skip, restore } = useQuickActions(job)

  return (
    <motion.li
      layout
      layoutId={`job-${job.id}`}
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.97 }}
      transition={{ type: 'spring', stiffness: 380, damping: 32 }}
      className="list-none"
      data-card
    >
      <div
        className={cn(
          'group relative flex rounded-xl border bg-ink-900/85 transition-[border-color,background-color,transform] focus-within:border-ink-500 hover:-translate-y-0.5 hover:border-ink-600 hover:bg-ink-850',
          waiting
            ? 'border-cue-400/40 shadow-[0_0_24px_-12px] shadow-cue-400/60'
            : 'border-ink-800',
          job.status === 'error' && 'border-rose-500/40',
        )}
      >
        {/* The whole card opens the job; the buttons sit above this link. */}
        <Link
          to={`/jobs/${job.id}`}
          data-job-card
          aria-label={`${jobTitle(job)} at ${jobCompany(job)}, ${STATUS_LABEL[job.status]}`}
          className="absolute inset-0 z-0 rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        />
        <div className="pointer-events-none relative min-w-0 flex-1 p-3.5">
          <p className="legend truncate !text-[9px] text-ink-400">{jobCompany(job)}</p>
          <h3 className="mt-1 line-clamp-2 text-[15px] leading-snug font-semibold text-ink-50">
            {jobTitle(job)}
          </h3>
          {where && <p className="mt-1 truncate text-[11px] text-ink-400">{where}</p>}
          {fit && (triage || filtered) && (
            <p
              data-fit
              title={job.fit?.reason}
              className={cn(
                'mt-1.5 line-clamp-2 text-[11px] leading-snug',
                fit.tone === 'good' ? 'text-accent/90' : 'text-amber-300/90',
              )}
            >
              {fit.text}
            </p>
          )}
          <div className="mt-3 flex items-center gap-2 text-[11px] text-ink-500">
            <span
              className={cn(
                'inline-flex items-center gap-1.5',
                waiting && 'text-cue-300',
                job.status === 'error' && 'text-rose-300',
              )}
            >
              {working && (
                <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-accent" />
              )}
              {filtered ? 'Filtered out' : STATUS_LABEL[job.status]}
            </span>
            <time
              dateTime={job.created_at}
              className="ml-auto"
              title={new Date(job.created_at).toLocaleString()}
            >
              {timeAgo(job.created_at)}
            </time>
          </div>
          {filtered && (
            <div className="pointer-events-auto absolute right-2.5 bottom-2.5 z-10 rounded-lg bg-ink-850 p-0.5 opacity-100 shadow-lg shadow-black/40 transition-opacity sm:opacity-0 sm:group-focus-within:opacity-100 sm:group-hover:opacity-100">
              <button
                type="button"
                data-restore
                onClick={() => restore.mutate()}
                disabled={restore.isPending}
                className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-xs text-ink-200 hover:bg-ink-800 hover:text-ink-50 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50"
              >
                <RotateCcw className="size-3.5" aria-hidden /> Restore
              </button>
            </div>
          )}
          {triage && (
            <div className="pointer-events-auto absolute right-2.5 bottom-2.5 z-10 flex gap-1 rounded-lg bg-ink-850 p-0.5 opacity-100 shadow-lg shadow-black/40 transition-opacity sm:opacity-0 sm:group-focus-within:opacity-100 sm:group-hover:opacity-100">
              <button
                type="button"
                onClick={() => start.mutate()}
                disabled={start.isPending}
                className="inline-flex h-7 items-center gap-1 rounded-md bg-accent px-2 text-xs font-medium text-ink-950 hover:bg-accent/90 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50"
              >
                <Play className="size-3.5" aria-hidden /> Start
              </button>
              <button
                type="button"
                data-skip
                onClick={() => skip.mutate()}
                disabled={skip.isPending}
                className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-xs text-ink-300 hover:bg-ink-800 hover:text-ink-50 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50"
              >
                <SkipForward className="size-3.5" aria-hidden /> Skip
              </button>
            </div>
          )}
        </div>
        <div className="perforation pointer-events-none relative flex w-[4.75rem] shrink-0 flex-col items-center justify-between gap-2 py-3">
          <span className="font-mono text-[10px] text-ink-500 tabular-nums">
            {flightNumber(job.id)}
          </span>
          <ScoreRing score={job.match_score} />
          <span className="flex flex-col items-center gap-1">
            <span
              title={source.label}
              className="font-mono text-[9px] tracking-[0.18em] text-ink-400"
            >
              {source.code}
            </span>
            {job.language && (
              <span className="font-mono text-[9px] tracking-[0.18em] text-ink-500">
                {job.language.toUpperCase()}
              </span>
            )}
          </span>
        </div>
      </div>
    </motion.li>
  )
}
