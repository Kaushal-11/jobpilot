import type { JobStatus } from './types'

/** The agent's route for one job, as waypoints. */
export const TRACK: { label: string; statuses: JobStatus[] }[] = [
  { label: 'Intake', statuses: ['fetching', 'needs_jd'] },
  { label: 'Analysis', statuses: ['analyzing'] },
  { label: 'Your answers', statuses: ['needs_input'] },
  { label: 'Tailoring', statuses: ['tailoring'] },
  { label: 'Contacts', statuses: ['contacts'] },
  { label: 'Review', statuses: ['review'] },
  { label: 'Done', statuses: ['done'] },
]

/** Index of the current waypoint: -1 before the first, TRACK.length when all are done. */
export function trackPosition(status: JobStatus): number {
  if (status === 'done') return TRACK.length
  return TRACK.findIndex((step) => step.statuses.includes(status))
}
