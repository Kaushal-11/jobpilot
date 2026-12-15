import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Command } from 'cmdk'
import { Building2, FileText, LayoutGrid, Link2, LoaderCircle, Radar, Search } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { errorMessage, keys, useJobs } from '../hooks/useJobs'
import { api, duplicateJobId } from '../lib/api'
import { parseJobInput, MIN_JD_CHARS } from '../lib/input'
import { jobCompany, jobTitle, STATUS_LABEL } from '../lib/status'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from './ui/dialog'
import { Kbd } from './ui/misc'

const itemClass =
  'flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-ink-200 data-[selected=true]:bg-ink-800 data-[selected=true]:text-ink-50 [&_svg]:size-4 [&_svg]:text-ink-400'

export function CommandBar({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()
  const client = useQueryClient()
  const jobs = useJobs()
  const companies = useQuery({ queryKey: keys.watchlist, queryFn: api.watchlist, enabled: open })
  const parsed = parseJobInput(value)

  const close = () => {
    onOpenChange(false)
    setValue('')
  }
  const go = (path: string) => {
    close()
    void navigate(path)
  }

  const addJob = async () => {
    if (parsed.kind !== 'url' && parsed.kind !== 'jd') return
    setBusy(true)
    try {
      const job = await api.createJob(
        parsed.kind === 'url' ? { url: parsed.url } : { jd_text: parsed.text },
      )
      await api.run(job.id)
      void client.invalidateQueries({ queryKey: keys.jobs })
      toast.success('Job added. The agent is reading it.')
      go(`/jobs/${job.id}`)
    } catch (error) {
      const existing = duplicateJobId(error)
      if (existing !== null) {
        toast.info('You already added this job.')
        go(`/jobs/${existing}`)
      } else {
        toast.error(errorMessage(error))
      }
    } finally {
      setBusy(false)
    }
  }

  const isPaste = parsed.kind === 'url' || parsed.kind === 'jd'

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? onOpenChange(true) : close())}>
      <DialogContent hideClose className="overflow-hidden p-0">
        <DialogTitle className="sr-only">Command bar</DialogTitle>
        <DialogDescription className="sr-only">
          Paste a job link or a full job description, or search your jobs.
        </DialogDescription>
        <Command
          label="Command bar"
          shouldFilter={!isPaste && parsed.kind !== 'short'}
          className="flex max-h-[70vh] flex-col"
        >
          <div className="flex items-start gap-3 border-b border-ink-800 px-4 py-3">
            <Search className="mt-1.5 size-4 shrink-0 text-ink-500" aria-hidden />
            <Command.Input
              value={value}
              onValueChange={setValue}
              placeholder="Paste a job link or the full JD, or search jobs and companies…"
              className="min-h-8 flex-1 bg-transparent text-[15px] text-ink-50 placeholder:text-ink-500 focus:outline-none"
            />
            <Kbd>Esc</Kbd>
          </div>
          <Command.List className="overflow-y-auto p-2">
            {isPaste && (
              <Command.Group
                heading="Add job"
                className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-ink-500 [&_[cmdk-group-heading]]:uppercase"
              >
                <Command.Item value="add-job" onSelect={() => void addJob()} className={itemClass}>
                  {busy ? (
                    <LoaderCircle className="animate-spin" aria-hidden />
                  ) : parsed.kind === 'url' ? (
                    <Link2 aria-hidden />
                  ) : (
                    <FileText aria-hidden />
                  )}
                  <span className="flex-1 truncate">
                    {parsed.kind === 'url'
                      ? `Add job from ${new URL(parsed.url).hostname}`
                      : `Add job from pasted JD (${parsed.text.length.toLocaleString()} characters)`}
                  </span>
                  <Kbd>Enter</Kbd>
                </Command.Item>
              </Command.Group>
            )}
            {parsed.kind === 'short' && (
              <p className="px-3 py-2 text-xs text-ink-500">
                Searching jobs. A pasted JD needs at least {MIN_JD_CHARS} characters; a link must
                start with http.
              </p>
            )}
            {!isPaste && (
              <>
                <Command.Empty className="px-3 py-6 text-center text-sm text-ink-500">
                  No matching jobs.
                </Command.Empty>
                <Command.Group
                  heading="Go to"
                  className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-ink-500 [&_[cmdk-group-heading]]:uppercase"
                >
                  <Command.Item
                    value="board pipeline"
                    onSelect={() => go('/')}
                    className={itemClass}
                  >
                    <LayoutGrid aria-hidden /> Pipeline board
                  </Command.Item>
                  <Command.Item
                    value="watchlist companies"
                    onSelect={() => go('/watchlist')}
                    className={itemClass}
                  >
                    <Radar aria-hidden /> Watchlist
                  </Command.Item>
                </Command.Group>
                {(jobs.data?.length ?? 0) > 0 && (
                  <Command.Group
                    heading="Jobs"
                    className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-ink-500 [&_[cmdk-group-heading]]:uppercase"
                  >
                    {jobs.data?.slice(0, 50).map((job) => (
                      <Command.Item
                        key={job.id}
                        value={`job-${job.id} ${jobTitle(job)} ${jobCompany(job)}`}
                        onSelect={() => go(`/jobs/${job.id}`)}
                        className={itemClass}
                      >
                        <span className="font-mono text-xs text-ink-500">#{job.id}</span>
                        <span className="flex-1 truncate">
                          {jobTitle(job)} <span className="text-ink-500">· {jobCompany(job)}</span>
                        </span>
                        <span className="text-xs text-ink-500">{STATUS_LABEL[job.status]}</span>
                      </Command.Item>
                    ))}
                  </Command.Group>
                )}
                {(companies.data?.length ?? 0) > 0 && (
                  <Command.Group
                    heading="Watchlist companies"
                    className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-ink-500 [&_[cmdk-group-heading]]:uppercase"
                  >
                    {companies.data?.map((company) => (
                      <Command.Item
                        key={company.id}
                        value={`company-${company.id} ${company.company}`}
                        onSelect={() => go(`/watchlist#company-${company.id}`)}
                        className={itemClass}
                      >
                        <Building2 aria-hidden />
                        <span className="flex-1 truncate">{company.company}</span>
                        {company.last_new_job_ids.length > 0 && (
                          <span className="text-xs text-accent">
                            {company.last_new_job_ids.length} new
                          </span>
                        )}
                      </Command.Item>
                    ))}
                  </Command.Group>
                )}
              </>
            )}
          </Command.List>
        </Command>
      </DialogContent>
    </Dialog>
  )
}
