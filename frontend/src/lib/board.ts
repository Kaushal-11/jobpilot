/** Board filters, the "your turn" list and the short codes printed on each card. */

import { jobCompany, jobTitle, WAITING_ON_YOU } from './status'
import type { Job, JobSource, JobStatus, Language } from './types'

export interface BoardFilter {
  query: string
  source: JobSource | 'all'
  language: Language | 'all'
}

export const EMPTY_FILTER: BoardFilter = { query: '', source: 'all', language: 'all' }

export const SOURCE_LABEL: Record<JobSource, string> = {
  link: 'Pasted link',
  text: 'Pasted JD',
  gmail: 'Gmail alert',
  watchlist: 'Watchlist',
  arbeitsagentur: 'Job agency (BA)',
}

/** Three-letter codes, printed on the card stub like an airport code. */
export const SOURCE_CODE: Record<JobSource, string> = {
  link: 'URL',
  text: 'TXT',
  gmail: 'GML',
  watchlist: 'WCH',
  arbeitsagentur: 'BA',
}

const PROVIDER: Record<string, { code: string; label: string }> = {
  stepstone: { code: 'STP', label: 'StepStone alert' },
  xing: { code: 'XNG', label: 'XING alert' },
  indeed: { code: 'IND', label: 'Indeed alert' },
}

/** The code and label for a card: Gmail jobs name the alert they came from. */
export function sourceOf(job: Job): { code: string; label: string } {
  const provider = job.source === 'gmail' ? job.listing?.provider : undefined
  if (provider && provider in PROVIDER) return PROVIDER[provider]
  return { code: SOURCE_CODE[job.source], label: SOURCE_LABEL[job.source] }
}

/** Place and job type from the listing, for the card: "Erlangen · For students". */
export function listingLine(job: Job): string | null {
  const kinds = (job.listing?.details ?? []).filter((d) => !/€|eur\b|\d{2}\.\d{3}/i.test(d))
  const parts = [job.location, kinds[0]].filter((p): p is string => Boolean(p && p.trim()))
  return parts.length ? parts.join(' · ') : null
}

/** The filter's note for a card: "Fit 82 · Werkstudent role in LLM agents". */
export function fitLine(job: Job): { text: string; tone: 'good' | 'low' } | null {
  const fit = job.fit
  if (!fit) return null
  const score = fit.score !== null ? `Fit ${fit.score}` : 'Rules'
  return { text: `${score} · ${fit.reason}`, tone: fit.verdict === 'in' ? 'good' : 'low' }
}

export function isFiltering(filter: BoardFilter): boolean {
  return filter.query.trim() !== '' || filter.source !== 'all' || filter.language !== 'all'
}

export function matchesFilter(job: Job, filter: BoardFilter): boolean {
  if (filter.source !== 'all' && job.source !== filter.source) return false
  if (filter.language !== 'all' && job.language !== filter.language) return false
  const words = filter.query.toLowerCase().split(/\s+/).filter(Boolean)
  if (words.length === 0) return true
  const haystack = [jobTitle(job), jobCompany(job), job.location ?? '', `#${job.id}`]
    .join(' ')
    .toLowerCase()
  return words.every((word) => haystack.includes(word))
}

/** What you have to do next for a job that waits on you. */
export const YOUR_MOVE: Partial<Record<JobStatus, string>> = {
  needs_jd: 'Paste the job description',
  needs_input: 'Answer the questions',
  review: 'Review and approve',
}

/** Jobs waiting on you, the longest waiting first. */
export function yourTurn(jobs: Job[]): Job[] {
  return jobs
    .filter((job) => WAITING_ON_YOU.has(job.status))
    .sort((a, b) => a.updated_at.localeCompare(b.updated_at) || a.id - b.id)
}

/** The job number as printed on the card: #045. */
export function flightNumber(id: number): string {
  return `#${String(id).padStart(3, '0')}`
}
