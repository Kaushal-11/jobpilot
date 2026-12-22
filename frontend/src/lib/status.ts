/** Status metadata: labels, board columns and which actions a status allows. */

import type { Job, JobStatus } from './types'

export const STATUS_LABEL: Record<JobStatus, string> = {
  new: 'New',
  fetching: 'Fetching',
  needs_jd: 'Needs JD',
  analyzing: 'Analyzing',
  needs_input: 'Needs your answers',
  tailoring: 'Tailoring',
  contacts: 'Contacts & drafts',
  review: 'Ready for review',
  done: 'Done',
  skipped: 'Skipped',
  error: 'Error',
}

/** Statuses where the agent waits for you. */
export const WAITING_ON_YOU: ReadonlySet<JobStatus> = new Set(['needs_jd', 'needs_input', 'review'])

/** Statuses where the agent works, if a run is going. */
export const AGENT_STEPS: ReadonlySet<JobStatus> = new Set([
  'fetching',
  'analyzing',
  'tailoring',
  'contacts',
])

export interface BoardColumn {
  id: string
  title: string
  statuses: JobStatus[]
}

export const BOARD_COLUMNS: BoardColumn[] = [
  { id: 'new', title: 'New', statuses: ['new'] },
  { id: 'intake', title: 'Intake', statuses: ['fetching', 'needs_jd'] },
  { id: 'analysis', title: 'Analysis', statuses: ['analyzing', 'needs_input'] },
  { id: 'tailoring', title: 'Tailoring', statuses: ['tailoring', 'contacts'] },
  { id: 'review', title: 'Review', statuses: ['review'] },
  { id: 'done', title: 'Done', statuses: ['done'] },
]

/** Jobs that failed; always on the board, they need a look. */
export const ERROR_LANE: BoardColumn = {
  id: 'error',
  title: 'Errors',
  statuses: ['error'],
}

/** Jobs you skipped. Like filtered-out jobs, they are hidden until you show them. */
export const SKIPPED_LANE: BoardColumn = {
  id: 'skipped',
  title: 'Skipped by you',
  statuses: ['skipped'],
}

const LANES = [ERROR_LANE, SKIPPED_LANE]

/** Jobs the filter skipped. They get their own lane, apart from the ones you skipped. */
export const FILTERED_LANE: BoardColumn = {
  id: 'filtered',
  title: 'Filtered out',
  statuses: [],
}

export function isFilteredOut(job: Job): boolean {
  return job.status === 'skipped' && job.fit?.verdict === 'out'
}

/** Jobs grouped by column id, newest first in each column. */
export function groupJobs(jobs: Job[]): Record<string, Job[]> {
  const groups: Record<string, Job[]> = { [FILTERED_LANE.id]: [] }
  for (const column of [...BOARD_COLUMNS, ...LANES]) groups[column.id] = []
  const columnOf = new Map<JobStatus, string>()
  for (const column of [...BOARD_COLUMNS, ...LANES]) {
    for (const status of column.statuses) columnOf.set(status, column.id)
  }
  for (const job of jobs) {
    const id = isFilteredOut(job) ? FILTERED_LANE.id : (columnOf.get(job.status) ?? ERROR_LANE.id)
    groups[id].push(job)
  }
  for (const list of Object.values(groups)) {
    list.sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id)
  }
  return groups
}

// Mirrors the backend: RUNNABLE in api/jobs.py and ALLOWED_TRANSITIONS in services/status.py.
const RUNNABLE: ReadonlySet<JobStatus> = new Set([
  'new',
  'fetching',
  'analyzing',
  'tailoring',
  'contacts',
  'error',
])
const SKIPPABLE: ReadonlySet<JobStatus> = new Set([
  'new',
  'fetching',
  'needs_jd',
  'analyzing',
  'needs_input',
  'tailoring',
  'contacts',
  'review',
])

export interface JobActions {
  run: boolean
  runLabel: string
  pasteJd: boolean
  answer: boolean
  review: boolean
  skip: boolean
  restore: boolean
}

export function jobActions(status: JobStatus): JobActions {
  return {
    run: RUNNABLE.has(status),
    runLabel: status === 'new' ? 'Start' : status === 'error' ? 'Retry' : 'Resume',
    pasteJd: status === 'needs_jd',
    answer: status === 'needs_input',
    review: status === 'review',
    skip: SKIPPABLE.has(status),
    restore: status === 'skipped',
  }
}

/** The role; before extraction, the JD's first line or the link's host. */
export function jobTitle(job: Job): string {
  const role = job.role ?? job.jd_extract?.role
  if (role) return role
  if (job.url) return hostOf(job.url)
  const firstLine = job.jd_text
    ?.split('\n')
    .find((line) => line.trim())
    ?.trim()
  if (firstLine) return firstLine.length > 80 ? `${firstLine.slice(0, 77)}…` : firstLine
  return `Job #${job.id}`
}

export function jobCompany(job: Job): string {
  return (
    job.company ??
    job.jd_extract?.company ??
    (job.source === 'text' ? 'Pasted JD' : 'Unknown company')
  )
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}
