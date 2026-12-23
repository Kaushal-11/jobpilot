/** A job's dates and your priority: what the Priorities page sorts and labels by. */

import { isFilteredOut } from './status'
import type { Job, JobDates } from './types'

export type PrioritySort = 'priority' | 'deadline' | 'newest'

export const SORT_LABEL: Record<PrioritySort, string> = {
  priority: 'Priority',
  deadline: 'Deadline soonest',
  newest: 'Newest',
}

/** The JD's dates (Claude's extract) win; the page or search dates fill the gaps. */
export function jobDates(job: Job): JobDates {
  const extract = job.jd_extract?.dates ?? {}
  const listing = job.listing?.dates ?? {}
  return {
    posted: extract.posted ?? listing.posted ?? null,
    apply_by: extract.apply_by ?? listing.apply_by ?? null,
    start: extract.start ?? listing.start ?? null,
  }
}

const DAY = 24 * 3600 * 1000

/** Whole days from today to an ISO day, by the calendar, not by hours. */
export function daysUntil(iso: string, now: Date = new Date()): number {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  const target = Date.UTC(y, m - 1, d)
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())
  return Math.round((target - today) / DAY)
}

export interface DeadlineLabel {
  text: string
  tone: 'passed' | 'soon' | 'later'
}

/** "passed", "today", "tomorrow", "in 3 days"; soon when 7 days or fewer remain. */
export function deadlineLabel(iso: string, now: Date = new Date()): DeadlineLabel {
  const days = daysUntil(iso, now)
  if (days < 0) return { text: 'passed', tone: 'passed' }
  const text = days === 0 ? 'today' : days === 1 ? 'tomorrow' : `in ${days} days`
  return { text, tone: days <= 7 ? 'soon' : 'later' }
}

/** '15 Jan 2027'. */
export function formatDay(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  })
}

/** Skipped, filtered-out and done jobs: off the list unless you ask for them. */
export function isFinished(job: Job): boolean {
  return job.status === 'skipped' || job.status === 'done' || isFilteredOut(job)
}

/** An open deadline sorts by date; a passed or missing one goes last. */
function deadlineKey(job: Job, now: Date): number {
  const due = jobDates(job).apply_by
  if (!due) return Number.POSITIVE_INFINITY
  const days = daysUntil(due, now)
  return days < 0 ? Number.MAX_SAFE_INTEGER : days
}

const newest = (a: Job, b: Job) => b.created_at.localeCompare(a.created_at)

export function sortJobs(jobs: Job[], sort: PrioritySort, now: Date = new Date()): Job[] {
  const byDeadline = (a: Job, b: Job) => deadlineKey(a, now) - deadlineKey(b, now)
  const compare: Record<PrioritySort, (a: Job, b: Job) => number> = {
    priority: (a, b) => (b.priority ?? 0) - (a.priority ?? 0) || byDeadline(a, b) || newest(a, b),
    deadline: (a, b) => byDeadline(a, b) || (b.priority ?? 0) - (a.priority ?? 0) || newest(a, b),
    newest,
  }
  return [...jobs].sort(compare[sort])
}

/** Rated jobs in the chosen order, then the ones without a priority. */
export function splitByRating(
  jobs: Job[],
  sort: PrioritySort,
  now: Date = new Date(),
): { rated: Job[]; unrated: Job[] } {
  return {
    rated: sortJobs(
      jobs.filter((job) => job.priority != null),
      sort,
      now,
    ),
    unrated: sortJobs(
      jobs.filter((job) => job.priority == null),
      sort,
      now,
    ),
  }
}
