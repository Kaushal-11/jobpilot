/** Filters page helpers: list editing and the fit-score preview. */

import type { Job } from './types'

export const FILTER_KEY = ['filter'] as const

/** Split pasted or typed text on commas and new lines, without repeats. */
export const fromLines = (text: string): string[] =>
  Array.from(
    new Set(
      text
        .split(/[\n,]/)
        .map((t) => t.trim())
        .filter(Boolean),
    ),
  )

/** Add terms to a list, ignoring case-insensitive repeats. */
export function addTerms(list: string[], text: string): string[] {
  const seen = new Set(list.map((t) => t.toLowerCase()))
  const out = [...list]
  for (const term of fromLines(text)) {
    if (!seen.has(term.toLowerCase())) {
      seen.add(term.toLowerCase())
      out.push(term)
    }
  }
  return out
}

/** Claude's fit scores on the board, for the threshold preview. */
export function fitScores(jobs: Job[]): number[] {
  return jobs
    .map((j) => (j.fit?.by === 'claude' ? j.fit.score : null))
    .filter((s): s is number => typeof s === 'number')
}

export interface FitBin {
  from: number
  to: number
  count: number
}

export const BIN_WIDTH = 5

/** Twenty bins of 5 points (0-4, ..., 95-100), so every slider step (5) is a bin edge. */
export function fitBins(scores: number[]): FitBin[] {
  const n = 100 / BIN_WIDTH
  const bins = Array.from({ length: n }, (_, i) => ({
    from: i * BIN_WIDTH,
    to: i === n - 1 ? 100 : i * BIN_WIDTH + BIN_WIDTH - 1,
    count: 0,
  }))
  for (const s of scores) bins[Math.min(n - 1, Math.max(0, Math.floor(s / BIN_WIDTH)))].count++
  return bins
}

export const FIT_PRESETS = [
  { label: 'Loose', value: 45, hint: 'See more, sort by hand' },
  { label: 'Balanced', value: 60, hint: 'The default' },
  { label: 'Strict', value: 75, hint: 'Only strong matches' },
] as const

/** What each job type means, for the type cards. */
export const JOB_TYPE_HINT: Record<string, string> = {
  werkstudent: 'Working student, part-time while enrolled',
  internship: 'Praktikum or internship, often 3 to 6 months',
  thesis: 'Bachelor or master thesis with a company',
  part_time: 'Teilzeit roles open to students',
  full_time: 'Vollzeit, usually after graduation',
  apprenticeship: 'Ausbildung or dual study programmes',
}
