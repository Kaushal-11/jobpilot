import { ArrowLeft, CircleAlert, ExternalLink, MapPin } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { LanguageFlag } from '../components/JobCard'
import { PriorityPicker } from '../components/PriorityPicker'
import { ActionBar } from '../components/job/ActionBar'
import { ContactsView } from '../components/job/ContactsView'
import { CvPanel } from '../components/job/CvPanel'
import { GapReportView } from '../components/job/GapReportView'
import { JdView, Legend } from '../components/job/JdView'
import { PasteJd } from '../components/job/PasteJd'
import { Questions } from '../components/job/Questions'
import { StepTrack } from '../components/job/StepTrack'
import { Timeline } from '../components/job/Timeline'
import { Writing } from '../components/job/Writing'
import { ScoreRing } from '../components/ScoreRing'
import { Badge, EmptyState, ErrorState, Panel, PanelTitle, Skeleton } from '../components/ui/misc'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs'
import { errorMessage, useAnswers, useJob } from '../hooks/useJobs'
import { ApiError } from '../lib/api'
import {
  AGENT_STEPS,
  hostOf,
  jobCompany,
  jobTitle,
  STATUS_LABEL,
  WAITING_ON_YOU,
} from '../lib/status'
import { flightNumber, SOURCE_LABEL } from '../lib/board'
import { deadlineLabel, formatDay, jobDates } from '../lib/priority'
import type { Job } from '../lib/types'
import { cn, formatDateTime } from '../lib/utils'

function defaultTab(job: Job): string {
  if (job.status === 'needs_input') return 'questions'
  if (job.status === 'review' || job.status === 'done') return 'cv'
  return 'overview'
}

function Header({ job }: { job: Job }) {
  const waiting = WAITING_ON_YOU.has(job.status)
  return (
    <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
      <div className="flex min-w-0 items-start gap-4">
        <ScoreRing score={job.match_score} size={52} />
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-400">
            <span className="text-ink-200">{jobCompany(job)}</span>
            {job.location && (
              <span className="inline-flex items-center gap-1">
                <MapPin className="size-3.5" aria-hidden /> {job.location}
              </span>
            )}
            <LanguageFlag language={job.language} />
            {job.url && (
              <a
                href={job.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 hover:text-accent"
              >
                {hostOf(job.url)} <ExternalLink className="size-3" aria-hidden />
              </a>
            )}
          </p>
          <h1 className="mt-1 font-display text-2xl font-semibold tracking-tight text-balance text-ink-50 sm:text-3xl">
            {jobTitle(job)}
          </h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
            <Badge
              tone={
                job.status === 'error'
                  ? 'danger'
                  : waiting
                    ? 'cue'
                    : job.status === 'done'
                      ? 'accent'
                      : 'neutral'
              }
            >
              {AGENT_STEPS.has(job.status) && (
                <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-current" />
              )}
              {STATUS_LABEL[job.status]}
            </Badge>
            <PriorityPicker job={job} />
            <span className="text-ink-500">
              {flightNumber(job.id)} · added {formatDateTime(job.created_at)} ·{' '}
              {SOURCE_LABEL[job.source]}
            </span>
          </div>
          <JobDatesLine job={job} />
        </div>
      </div>
      <ActionBar job={job} />
    </div>
  )
}

/** Posted, deadline and start date, when the page, search or JD gave them. */
function JobDatesLine({ job }: { job: Job }) {
  const dates = jobDates(job)
  const due = dates.apply_by ? deadlineLabel(dates.apply_by) : null
  if (!dates.posted && !dates.apply_by && !dates.start) return null
  return (
    <p className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-400">
      {dates.posted && <span>Posted {formatDay(dates.posted)}</span>}
      {dates.apply_by && due && (
        <span className={cn(due.tone === 'soon' && 'font-medium text-cue-300')}>
          Apply by {formatDay(dates.apply_by)} ({due.text})
        </span>
      )}
      {dates.start && <span>Start {dates.start}</span>}
    </p>
  )
}

/** Title and actions, pinned under the app header once the page header scrolls away. */
function CompactBar({ job, show }: { job: Job; show: boolean }) {
  return (
    <AnimatePresence>
      {show && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ duration: 0.15 }}
          className="fixed inset-x-0 top-14 z-20 border-b border-ink-800/80 bg-ink-950/85 backdrop-blur-md"
        >
          <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-3 px-4 sm:px-6">
            <ScoreRing score={job.match_score} size={30} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-ink-50">{jobTitle(job)}</p>
              <p className="truncate text-xs text-ink-400">
                {jobCompany(job)} · {STATUS_LABEL[job.status]}
              </p>
            </div>
            <div className="hidden sm:block">
              <ActionBar job={job} />
            </div>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

function Overview({ job }: { job: Job }) {
  const skills = job.gap_report?.skills ?? []
  return (
    <div className="grid gap-6 2xl:grid-cols-2">
      <Panel>
        <PanelTitle>Gap report</PanelTitle>
        {job.gap_report ? (
          <GapReportView report={job.gap_report} />
        ) : (
          <EmptyState title="No gap report yet">
            The agent writes it after reading the JD.
          </EmptyState>
        )}
      </Panel>
      <Panel>
        <PanelTitle aside={skills.length > 0 && <Legend />}>Job description</PanelTitle>
        {job.jd_text ? (
          <JdView text={job.jd_text} skills={skills} />
        ) : (
          <EmptyState title="No JD text yet">The agent fetches it from the link.</EmptyState>
        )}
      </Panel>
    </div>
  )
}

export function JobPage() {
  const id = Number(useParams().id)
  const job = useJob(id)
  const answers = useAnswers(id)

  if (job.isPending) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-20 w-2/3" />
        <Skeleton className="h-96" />
      </div>
    )
  }
  if (job.isError) {
    const notFound = job.error instanceof ApiError && job.error.status === 404
    return notFound ? (
      <EmptyState title={`Job #${id} does not exist`}>
        <Link to="/" className="text-accent hover:underline">
          Back to the board
        </Link>
      </EmptyState>
    ) : (
      <ErrorState message={errorMessage(job.error)} onRetry={() => void job.refetch()} />
    )
  }

  const data = job.data
  const open = answers.data?.filter((a) => a.answer === null).length ?? 0
  return <JobView job={data} open={open} />
}

function JobView({ job: data, open }: { job: Job; open: number }) {
  const headerRef = useRef<HTMLDivElement>(null)
  const [pinned, setPinned] = useState(false)
  useEffect(() => {
    const el = headerRef.current
    if (!el || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(([entry]) => setPinned(!entry.isIntersecting), {
      rootMargin: '-56px 0px 0px 0px',
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-6">
      <Link
        to="/"
        className="inline-flex items-center gap-1.5 text-sm text-ink-400 hover:text-ink-100 focus-visible:outline-2 focus-visible:outline-accent"
      >
        <ArrowLeft className="size-4" aria-hidden /> Board
      </Link>
      <div ref={headerRef}>
        <Header job={data} />
      </div>
      <div className="overflow-x-auto rounded-xl border border-ink-800/70 bg-ink-900/40 px-4 py-3">
        <StepTrack status={data.status} />
      </div>
      <CompactBar job={data} show={pinned} />

      {data.status === 'error' && data.error_message && (
        <div
          role="alert"
          className="flex gap-3 rounded-xl border border-rose-500/30 bg-rose-500/5 p-4 text-sm text-rose-200"
        >
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-rose-400" aria-hidden />
          <span>{data.error_message}</span>
        </div>
      )}
      {data.status === 'needs_jd' && <PasteJd job={data} />}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <Tabs key={`${data.id}-${defaultTab(data)}`} defaultValue={defaultTab(data)}>
          <TabsList aria-label="Job sections">
            <TabsTrigger value="overview">Overview</TabsTrigger>
            <TabsTrigger value="questions">
              Questions
              {open > 0 && (
                <span
                  className={cn(
                    'rounded-full px-1.5 font-mono text-[10px]',
                    'bg-cue-400/15 text-cue-300',
                  )}
                >
                  {open}
                </span>
              )}
            </TabsTrigger>
            <TabsTrigger value="cv">CV</TabsTrigger>
            <TabsTrigger value="writing">Letter & drafts</TabsTrigger>
            <TabsTrigger value="contacts">Contacts</TabsTrigger>
          </TabsList>
          <TabsContent value="overview">
            <Overview job={data} />
          </TabsContent>
          <TabsContent value="questions">
            <Questions job={data} />
          </TabsContent>
          <TabsContent value="cv">
            <CvPanel job={data} />
          </TabsContent>
          <TabsContent value="writing">
            <Writing job={data} />
          </TabsContent>
          <TabsContent value="contacts">
            <ContactsView job={data} />
          </TabsContent>
        </Tabs>
        <aside aria-label="Timeline" className="lg:sticky lg:top-20 lg:self-start">
          <Panel className="max-h-[calc(100vh-7rem)] overflow-y-auto">
            <PanelTitle>Agent timeline</PanelTitle>
            <Timeline jobId={data.id} />
          </Panel>
        </aside>
      </div>
    </motion.div>
  )
}
