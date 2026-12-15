import type { AtsKind } from './types'

/** Guess the ATS from the careers URL, so the common cases need no choice. */
export function guessAts(url: string): AtsKind {
  const u = url.toLowerCase()
  if (u.includes('greenhouse.io')) return 'greenhouse'
  if (u.includes('lever.co')) return 'lever'
  if (u.includes('personio.')) return 'personio'
  if (u.includes('smartrecruiters.com')) return 'smartrecruiters'
  if (u.includes('ashbyhq.com')) return 'ashby'
  if (u.includes('myworkdayjobs.com')) return 'workday'
  return 'html'
}
