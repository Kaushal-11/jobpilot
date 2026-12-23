import { Search } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { PriorityPicker } from '../components/PriorityPicker'
import { EmptyState, ErrorState, Skeleton } from '../components/ui/misc'
import { errorMessage, useJobs } from '../hooks/useJobs'
import {
  deadlineLabel,
  formatDay,
  isFinished,
  jobDates,
  SORT_LABEL,
  splitByRating,
  type PrioritySort,
} from '../lib/priority'
import { jobCompany, jobTitle, STATUS_LABEL } from '../lib/status'
import type { Job } from '../lib/types'
import { cn, timeAgo } from '../lib/utils'

const SORT_KEY = 'jobpilot.prioritySort'
const SHOW_FINISHED_KEY = 'jobpilot.priorityShowFinished'

function useStored<T extends string>(key: string, fallback: T, allowed: readonly T[]) {
  const [value, setValue] = useState<T>(() => {
    const saved = window.localStorage.getItem(key) as T | null
    return saved && allowed.includes(saved) ? saved : fallback
  })
  const update = (next: T) => {
    setValue(next)
    window.localStorage.setItem(key, next)
  }
  return [value, update] as const
}

const SORTS = Object.keys(SORT_LABEL) as PrioritySort[]

function Deadline({ iso }: { iso: string }) {
  const label = deadlineLabel(iso)
  return (
    <span className="flex flex-col">
      <span className="text-ink-200">{formatDay(iso)}</span>
      <span
        className={cn(
          'text-xs',
          label.tone === 'passed' && 'text-ink-500 line-through',
          label.tone === 'soon' && 'font-medium text-cue-300',
          label.tone === 'later' && 'text-ink-500',
        )}
      >
        {label.text}
      </span>
    </span>
  )
}

function Row({ job }: { job: Job }) {
  const dates = jobDates(job)
  return (
    <tr className="border-t border-ink-800/70 align-top hover:bg-ink-900/40">
      <td className="py-2.5 pr-3 pl-4">
        <PriorityPicker job={job} />
      </td>
      <td className="max-w-[22rem] py-2.5 pr-3">
        <Link to={`/jobs/${job.id}`} className="font-medium text-ink-50 hover:text-accent">
          {jobTitle(job)}
        </Link>
        <p className="truncate text-xs text-ink-400">
          {jobCompany(job)}
          {job.location ? ` · ${job.location}` : ''}
        </p>
      </td>
      <td className="py-2.5 pr-3 text-xs whitespace-nowrap text-ink-300">
        {STATUS_LABEL[job.status]}
      </td>
      <td className="py-2.5 pr-3 font-mono text-xs text-ink-300 tabular-nums">
        {job.match_score ?? '-'}
      </td>
      <td className="py-2.5 pr-3 text-xs whitespace-nowrap text-ink-300">
        {dates.posted ? formatDay(dates.posted) : <span className="text-ink-600">-</span>}
      </td>
      <td className="py-2.5 pr-3 text-xs whitespace-nowrap">
        {dates.apply_by ? (
          <Deadline iso={dates.apply_by} />
        ) : (
          <span className="text-ink-600">-</span>
        )}
      </td>
      <td
        className="max-w-[9rem] truncate py-2.5 pr-3 text-xs text-ink-300"
        title={dates.start ?? ''}
      >
        {dates.start ?? <span className="text-ink-600">-</span>}
      </td>
      <td className="py-2.5 pr-4 text-xs whitespace-nowrap text-ink-500">
        {timeAgo(job.created_at)}
      </td>
    </tr>
  )
}

function JobTable({ jobs, caption }: { jobs: Job[]; caption: string }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-ink-800 bg-ink-900/60">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="legend text-ink-500">
            <th scope="col" className="py-2 pr-3 pl-4 font-normal">
              Priority
            </th>
            <th scope="col" className="py-2 pr-3 font-normal">
              Role
            </th>
            <th scope="col" className="py-2 pr-3 font-normal">
              Status
            </th>
            <th scope="col" className="py-2 pr-3 font-normal">
              Match
            </th>
            <th scope="col" className="py-2 pr-3 font-normal">
              Posted
            </th>
            <th scope="col" className="py-2 pr-3 font-normal">
              Apply by
            </th>
            <th scope="col" className="py-2 pr-3 font-normal">
              Start
            </th>
            <th scope="col" className="py-2 pr-4 font-normal">
              Added
            </th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => (
            <Row key={job.id} job={job} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function PrioritiesPage() {
  const jobs = useJobs()
  const [sort, setSort] = useStored<PrioritySort>(SORT_KEY, 'priority', SORTS)
  const [showFinished, setShowFinished] = useStored(SHOW_FINISHED_KEY, '0', ['0', '1'])
  const [query, setQuery] = useState('')

  const all = jobs.data ?? []
  const finishedCount = all.filter(isFinished).length
  const q = query.trim().toLowerCase()
  const visible = all.filter(
    (job) =>
      (showFinished === '1' || !isFinished(job)) &&
      (!q || `${jobTitle(job)} ${jobCompany(job)}`.toLowerCase().includes(q)),
  )
  const { rated, unrated } = splitByRating(visible, sort)

  return (
    <div className="space-y-6 pb-20">
      <div>
        <p className="legend !text-accent">Plan</p>
        <h1 className="mt-1 font-display text-4xl font-bold tracking-tight text-ink-50">
          Priorities
        </h1>
        <p className="mt-1 max-w-2xl text-sm text-ink-400">
          Rate jobs from 1 to 10 and see their posting date, application deadline and start date in
          one list. Deadlines 7 days away or closer are highlighted.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <label className="relative flex min-w-56 flex-1 items-center sm:max-w-xs">
          <Search className="pointer-events-none absolute left-3 size-4 text-ink-500" aria-hidden />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter by role or company"
            aria-label="Filter by role or company"
            className="h-9 w-full rounded-lg border border-ink-800 bg-ink-900/70 pr-3 pl-9 text-sm text-ink-100 placeholder:text-ink-500 focus-visible:border-accent/60 focus-visible:ring-2 focus-visible:ring-accent/25 focus-visible:outline-none"
          />
        </label>
        <div className="flex items-center gap-1.5" role="group" aria-label="Sort by">
          {SORTS.map((key) => (
            <button
              key={key}
              type="button"
              aria-pressed={sort === key}
              onClick={() => setSort(key)}
              className={cn(
                'h-8 rounded-full border px-3 text-xs transition-colors',
                sort === key
                  ? 'border-accent/50 bg-accent/15 text-accent'
                  : 'border-ink-800 text-ink-400 hover:border-ink-700 hover:text-ink-200',
              )}
            >
              {SORT_LABEL[key]}
            </button>
          ))}
        </div>
        {finishedCount > 0 && (
          <button
            type="button"
            onClick={() => setShowFinished(showFinished === '1' ? '0' : '1')}
            className="ml-auto text-xs text-ink-400 underline-offset-2 hover:text-accent hover:underline"
          >
            {showFinished === '1' ? 'Hide' : 'Show'} {finishedCount} finished and skipped
          </button>
        )}
      </div>

      {jobs.isPending ? (
        <Skeleton className="h-96" />
      ) : jobs.isError ? (
        <ErrorState message={errorMessage(jobs.error)} onRetry={() => void jobs.refetch()} />
      ) : rated.length + unrated.length === 0 ? (
        <EmptyState title={query ? 'No job matches that filter' : 'No open jobs yet'}>
          Jobs from the board show up here.
        </EmptyState>
      ) : (
        <>
          {rated.length > 0 && <JobTable jobs={rated} caption="Rated jobs" />}
          {unrated.length > 0 && (
            <section className="space-y-3">
              <h2 className="legend !text-ink-400">Not rated yet · {unrated.length}</h2>
              <JobTable jobs={unrated} caption="Jobs not rated yet" />
            </section>
          )}
        </>
      )}
    </div>
  )
}
