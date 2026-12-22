import { AnimatePresence, LayoutGroup, motion } from 'motion/react'
import { useMutation } from '@tanstack/react-query'
import {
  ArrowRight,
  ChevronRight,
  Command as CommandIcon,
  Filter,
  RefreshCw,
  Search,
  X,
} from 'lucide-react'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useOutletContext } from 'react-router'
import { toast } from 'sonner'
import { FlightPath } from '../components/FlightPath'
import { JobCard } from '../components/JobCard'
import { Button } from '../components/ui/button'
import { ErrorState, Kbd, Skeleton } from '../components/ui/misc'
import { errorMessage, useJobs } from '../hooks/useJobs'
import { FOCUS_SEARCH_EVENT } from '../hooks/useShortcuts'
import {
  type BoardFilter,
  EMPTY_FILTER,
  flightNumber,
  isFiltering,
  matchesFilter,
  SOURCE_LABEL,
  YOUR_MOVE,
  yourTurn,
} from '../lib/board'
import {
  BOARD_COLUMNS,
  ERROR_LANE,
  FILTERED_LANE,
  groupJobs,
  isFilteredOut,
  jobCompany,
  jobTitle,
  SKIPPED_LANE,
} from '../lib/status'
import { api } from '../lib/api'
import { checkNowMessage } from '../lib/checks'
import type { Job, JobSource, Language } from '../lib/types'
import { cn } from '../lib/utils'

export interface ShellContext {
  openCommandBar: () => void
}

/** Jobs that wait on you, each with the one thing it needs from you. */
function YourTurn({ jobs }: { jobs: Job[] }) {
  if (jobs.length === 0) return null
  return (
    <section aria-labelledby="your-turn" className="relative mb-6">
      <h2 id="your-turn" className="legend mb-2 !text-cue-300">
        Your turn · {jobs.length}
      </h2>
      <ul className="flex gap-3 overflow-x-auto pb-1">
        {jobs.map((job) => (
          <li key={job.id} className="shrink-0">
            <Link
              to={`/jobs/${job.id}`}
              className="group flex w-72 items-center gap-3 rounded-xl border border-cue-400/30 bg-cue-400/[0.06] px-3.5 py-2.5 transition-colors hover:border-cue-400/60 hover:bg-cue-400/10 focus-visible:outline-2 focus-visible:outline-accent"
            >
              <span className="font-mono text-[10px] text-cue-300/80">{flightNumber(job.id)}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-ink-50">
                  {jobTitle(job)}
                </span>
                <span className="block truncate text-xs text-cue-200/80">
                  {YOUR_MOVE[job.status]} · {jobCompany(job)}
                </span>
              </span>
              <ArrowRight
                aria-hidden
                className="size-4 shrink-0 text-cue-300 transition-transform group-hover:translate-x-0.5"
              />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Chip({
  active,
  onClick,
  children,
}: {
  active: boolean
  onClick: () => void
  children: ReactNode
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        'rounded-full border px-2.5 py-1 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-accent',
        active
          ? 'border-accent/50 bg-accent-soft text-accent'
          : 'border-ink-800 text-ink-400 hover:border-ink-600 hover:text-ink-100',
      )}
    >
      {children}
    </button>
  )
}

function Filters({
  filter,
  onChange,
  shown,
  total,
}: {
  filter: BoardFilter
  onChange: (next: BoardFilter) => void
  shown: number
  total: number
}) {
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const focus = () => input.current?.focus()
    window.addEventListener(FOCUS_SEARCH_EVENT, focus)
    return () => window.removeEventListener(FOCUS_SEARCH_EVENT, focus)
  }, [])
  const set = (patch: Partial<BoardFilter>) => onChange({ ...filter, ...patch })

  return (
    <div className="relative mb-4 flex flex-wrap items-center gap-x-4 gap-y-2">
      <label className="relative flex h-9 w-full items-center sm:w-72">
        <span className="sr-only">Search jobs</span>
        <Search className="pointer-events-none absolute left-3 size-4 text-ink-500" aria-hidden />
        <input
          ref={input}
          value={filter.query}
          onChange={(e) => set({ query: e.target.value })}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              set({ query: '' })
              e.currentTarget.blur()
            }
          }}
          placeholder="Search role, company, place, #id"
          className="h-9 w-full rounded-lg border border-ink-800 bg-ink-900/70 pr-9 pl-9 text-sm text-ink-100 placeholder:text-ink-500 focus-visible:border-accent/60 focus-visible:ring-2 focus-visible:ring-accent/25 focus-visible:outline-none"
        />
        <span className="pointer-events-none absolute right-2">
          <Kbd>/</Kbd>
        </span>
      </label>
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Source">
        <Chip active={filter.source === 'all'} onClick={() => set({ source: 'all' })}>
          All sources
        </Chip>
        {(Object.keys(SOURCE_LABEL) as JobSource[]).map((source) => (
          <Chip
            key={source}
            active={filter.source === source}
            onClick={() => set({ source: filter.source === source ? 'all' : source })}
          >
            {SOURCE_LABEL[source]}
          </Chip>
        ))}
      </div>
      <div className="flex items-center gap-1.5" role="group" aria-label="Language">
        {(['en', 'de'] as Language[]).map((language) => (
          <Chip
            key={language}
            active={filter.language === language}
            onClick={() => set({ language: filter.language === language ? 'all' : language })}
          >
            {language.toUpperCase()}
          </Chip>
        ))}
      </div>
      {isFiltering(filter) && (
        <span className="flex items-center gap-2 text-xs text-ink-400">
          {shown} of {total}
          <button
            type="button"
            onClick={() => onChange(EMPTY_FILTER)}
            className="inline-flex items-center gap-1 rounded px-1 text-ink-300 hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
          >
            <X className="size-3.5" aria-hidden /> Clear
          </button>
        </span>
      )}
    </div>
  )
}

/** A folded lane under the board: filtered-out jobs, or skipped and failed ones. */
function Lane({
  id,
  title,
  jobs,
  hint,
  defaultOpen = false,
}: {
  id: string
  title: string
  jobs: Job[]
  hint?: ReactNode
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  if (jobs.length === 0) return null
  return (
    <section className="mt-4" aria-labelledby={`col-${id}`}>
      <button
        type="button"
        id={`col-${id}`}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="legend flex items-center gap-2 rounded-lg px-2 py-1 hover:text-ink-100 focus-visible:outline-2 focus-visible:outline-accent"
      >
        <ChevronRight
          aria-hidden
          className={cn('size-3.5 transition-transform', open && 'rotate-90')}
        />
        {title} ({jobs.length})
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="overflow-hidden"
          >
            {hint && <p className="mt-1 px-2 text-xs text-ink-500">{hint}</p>}
            <ul className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {jobs.map((job) => (
                <JobCard key={job.id} job={job} />
              ))}
            </ul>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  )
}

/** Look for new jobs now (Gmail alerts through n8n, and the watchlist) instead of
 *  waiting for n8n's next hourly run. New jobs arrive through the live stream. */
function CheckNowButton() {
  const check = useMutation({
    mutationFn: api.checkNow,
    onSuccess: (result) => {
      const { tone, text } = checkNowMessage(result)
      toast[tone](text)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  return (
    <Button
      onClick={() => check.mutate()}
      disabled={check.isPending}
      title="Read new Gmail job alerts and check the watchlist now"
    >
      <RefreshCw aria-hidden className={cn(check.isPending && 'animate-spin')} />
      {check.isPending ? 'Checking' : 'Check now'}
    </Button>
  )
}

const SHOW_SKIPPED_KEY = 'jobpilot.showSkipped'

/** Whether skipped jobs (yours and the filter's) are shown; hidden unless you turned them
 *  on (remembered). They stay in the database, so the same posting is never added again. */
function useShowSkipped(): [boolean, (show: boolean) => void] {
  const [show, setShow] = useState(() => window.localStorage.getItem(SHOW_SKIPPED_KEY) === '1')
  const update = (next: boolean) => {
    setShow(next)
    window.localStorage.setItem(SHOW_SKIPPED_KEY, next ? '1' : '0')
  }
  return [show, update]
}

export function BoardPage() {
  const { openCommandBar } = useOutletContext<ShellContext>()
  const jobs = useJobs()
  const [filter, setFilter] = useState<BoardFilter>(EMPTY_FILTER)
  const [showSkipped, setShowSkipped] = useShowSkipped()
  const all = useMemo(() => jobs.data ?? [], [jobs.data])
  const skipped = useMemo(() => all.filter((j) => j.status === 'skipped'), [all])
  const filteredOut = skipped.filter(isFilteredOut).length
  const visible = useMemo(() => all.filter((job) => matchesFilter(job, filter)), [all, filter])
  const groups = groupJobs(visible)
  const waiting = useMemo(() => yourTurn(all), [all])
  const active = all.filter((j) => j.status !== 'skipped' && j.status !== 'done').length

  const scrollTo = (columnId: string) =>
    document
      .getElementById(`col-${columnId}`)
      ?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'start' })

  return (
    <div className="relative">
      <div
        aria-hidden
        className="grid-backdrop pointer-events-none absolute inset-x-0 -top-6 h-3"
      />
      <div className="relative mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="legend !text-accent">Pipeline</p>
          <h1 className="mt-1 font-display text-4xl font-bold tracking-tight text-ink-50">
            {jobs.data ? (
              <>
                {active} <span className="text-ink-500">in flight</span>
              </>
            ) : (
              'Jobs'
            )}
          </h1>
          {jobs.data && (
            <p className="mt-1 text-sm text-ink-400">
              {all.length - skipped.length} {all.length - skipped.length === 1 ? 'job' : 'jobs'} in
              total
              {waiting.length > 0 && (
                <span className="text-cue-300"> · {waiting.length} waiting on you</span>
              )}
              {skipped.length > 0 && (
                <>
                  {' · '}
                  <button
                    type="button"
                    aria-pressed={showSkipped}
                    onClick={() => setShowSkipped(!showSkipped)}
                    className="rounded text-ink-500 underline-offset-2 hover:text-ink-200 hover:underline focus-visible:outline-2 focus-visible:outline-accent"
                    title="Jobs you or the filter skipped. They stay hidden; restore any of them."
                  >
                    {showSkipped ? 'Hide' : 'Show'} {skipped.length} skipped
                    {filteredOut > 0 && ` (${filteredOut} by the filter)`}
                  </button>
                </>
              )}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CheckNowButton />
          <Button variant="primary" onClick={openCommandBar}>
            <CommandIcon aria-hidden /> Add a job <Kbd>Ctrl K</Kbd>
          </Button>
        </div>
      </div>

      {jobs.isError && (
        <ErrorState message={errorMessage(jobs.error)} onRetry={() => void jobs.refetch()} />
      )}

      {jobs.data?.length === 0 && (
        <div className="relative mb-6 rounded-2xl border border-dashed border-ink-700 p-10 text-center">
          <p className="font-display text-lg text-ink-100">Nothing on the runway yet</p>
          <p className="mx-auto mt-1 max-w-md text-sm text-ink-400">
            Paste a job link or a full job description and the agent reads it, checks it against
            your CV and asks you what it needs.
          </p>
          <Button variant="primary" className="mt-5" onClick={openCommandBar}>
            Add your first job
          </Button>
        </div>
      )}

      <YourTurn jobs={waiting} />
      {all.length > 0 && <FlightPath groups={groups} onSelect={scrollTo} />}
      {all.length > 0 && (
        <Filters filter={filter} onChange={setFilter} shown={visible.length} total={all.length} />
      )}

      <LayoutGroup>
        <div className="relative grid snap-x snap-mandatory auto-cols-[minmax(17rem,1fr)] grid-flow-col gap-4 overflow-x-auto pb-4">
          {BOARD_COLUMNS.map((column, index) => {
            const list = groups[column.id]
            return (
              <section
                key={column.id}
                id={`col-${column.id}`}
                aria-labelledby={`col-title-${column.id}`}
                className="flex min-h-48 snap-start flex-col rounded-2xl border border-ink-800/70 bg-ink-950/40 p-2"
              >
                <h2
                  id={`col-title-${column.id}`}
                  className="legend flex items-center justify-between px-2 pt-1 pb-2.5"
                >
                  <span>
                    <span aria-hidden className="text-ink-700">
                      {String(index + 1).padStart(2, '0')}{' '}
                    </span>
                    {column.title}
                  </span>
                  <span className={cn('tabular-nums', list.length > 0 && 'text-ink-200')}>
                    {list.length}
                  </span>
                </h2>
                {jobs.isPending ? (
                  <div className="space-y-2">
                    <Skeleton className="h-28" />
                    <Skeleton className="h-28 opacity-60" />
                  </div>
                ) : list.length === 0 ? (
                  <p className="px-2 py-6 text-center text-xs text-ink-600">
                    {isFiltering(filter) ? 'No matches here' : 'Clear sky'}
                  </p>
                ) : (
                  <ul className="flex flex-1 flex-col gap-2">
                    <AnimatePresence initial={false}>
                      {list.map((job) => (
                        <JobCard key={job.id} job={job} />
                      ))}
                    </AnimatePresence>
                  </ul>
                )}
              </section>
            )
          })}
        </div>

        <Lane id={ERROR_LANE.id} title={ERROR_LANE.title} jobs={groups[ERROR_LANE.id]} />
        {showSkipped && (
          <Lane
            id={FILTERED_LANE.id}
            title={FILTERED_LANE.title}
            defaultOpen
            jobs={groups[FILTERED_LANE.id]}
            hint={
              <>
                Skipped by the filter, each with its reason. Restore puts a job back in New.{' '}
                <Link
                  to="/filters"
                  className="inline-flex items-center gap-1 text-accent hover:underline"
                >
                  <Filter className="size-3" aria-hidden /> Filter settings
                </Link>
              </>
            }
          />
        )}
        {showSkipped && (
          <Lane
            id={SKIPPED_LANE.id}
            title={SKIPPED_LANE.title}
            jobs={groups[SKIPPED_LANE.id]}
            defaultOpen
          />
        )}
      </LayoutGroup>
    </div>
  )
}
