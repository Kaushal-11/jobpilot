import { Link } from 'react-router'
import { isFilteredOut, jobTitle, STATUS_LABEL } from '../lib/status'
import type { Job } from '../lib/types'
import { cn, timeAgo } from '../lib/utils'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from './ui/dialog'

/** Every job JobPilot has for one company, newest first, as a table with links. */
export function CompanyJobsDialog({
  company,
  jobs,
  open,
  onOpenChange,
}: {
  company: string
  jobs: Job[]
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const sorted = [...jobs].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="top-[8vh] w-[min(56rem,calc(100vw-2rem))]">
        <div className="border-b border-ink-800 px-5 py-4">
          <DialogTitle>Jobs at {company}</DialogTitle>
          <DialogDescription className="mt-1">
            {jobs.length} {jobs.length === 1 ? 'job' : 'jobs'} in JobPilot, newest first. Skipped
            and filtered-out jobs are listed too.
          </DialogDescription>
        </div>
        <div className="max-h-[70vh] overflow-y-auto">
          <table className="w-full text-left text-sm">
            <thead className="sticky top-0 bg-ink-900 text-xs text-ink-500">
              <tr>
                <th className="px-5 py-2 font-medium">#</th>
                <th className="px-2 py-2 font-medium">Role</th>
                <th className="px-2 py-2 font-medium">Location</th>
                <th className="px-2 py-2 font-medium">Status</th>
                <th className="px-5 py-2 text-right font-medium">Added</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((job) => {
                const hidden = job.status === 'skipped'
                return (
                  <tr key={job.id} className="border-t border-ink-800/70 hover:bg-ink-850">
                    <td className="px-5 py-2 font-mono text-xs text-ink-500">{job.id}</td>
                    <td className="px-2 py-2">
                      <Link
                        to={`/jobs/${job.id}`}
                        onClick={() => onOpenChange(false)}
                        className={cn(
                          'hover:text-accent hover:underline',
                          hidden ? 'text-ink-400' : 'text-ink-100',
                        )}
                      >
                        {jobTitle(job)}
                      </Link>
                    </td>
                    <td className="px-2 py-2 text-xs text-ink-400">{job.location ?? '-'}</td>
                    <td className="px-2 py-2 text-xs">
                      <span className={hidden ? 'text-ink-500' : 'text-ink-200'}>
                        {isFilteredOut(job) ? 'Filtered out' : STATUS_LABEL[job.status]}
                      </span>
                    </td>
                    <td className="px-5 py-2 text-right text-xs text-ink-500">
                      {timeAgo(job.created_at)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </DialogContent>
    </Dialog>
  )
}
