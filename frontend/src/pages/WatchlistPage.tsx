import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLink, Pencil, Plus, Radar, RefreshCw, Search, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation } from 'react-router'
import { toast } from 'sonner'
import { CompanyJobsDialog } from '../components/CompanyJobsDialog'
import { JobAgencyPanel } from '../components/JobAgencyPanel'
import { Button } from '../components/ui/button'
import { ConfirmDialog } from '../components/ui/confirm'
import {
  Badge,
  EmptyState,
  ErrorState,
  Input,
  Panel,
  PanelTitle,
  Skeleton,
} from '../components/ui/misc'
import { errorMessage, keys, useJobs } from '../hooks/useJobs'
import { api } from '../lib/api'
import type { AtsKind, Job, WatchlistCompany } from '../lib/types'
import { guessAts } from '../lib/watchlist'
import { timeAgo } from '../lib/utils'

const SHOWN_IDS = 5 // new-match links on a card; the rest are in the company's job list

const ATS: { value: AtsKind; label: string }[] = [
  { value: 'html', label: 'Careers page' },
  { value: 'greenhouse', label: 'Greenhouse' },
  { value: 'lever', label: 'Lever' },
  { value: 'ashby', label: 'Ashby' },
  { value: 'personio', label: 'Personio' },
  { value: 'smartrecruiters', label: 'SmartRecruiters' },
  { value: 'workday', label: 'Workday' },
]

const RUN_KEY = ['watchlist', 'run'] as const
const isUrl = (value: string) => /^https?:\/\/\S+\.\S+/.test(value.trim())

type Filter = 'all' | 'matches' | 'manual' | 'problems' | 'no-link'

export function WatchlistPage() {
  const client = useQueryClient()
  const list = useQuery({ queryKey: keys.watchlist, queryFn: api.watchlist })
  const run = useQuery({
    queryKey: RUN_KEY,
    queryFn: api.watchlistRun,
    // While a run goes, poll it and the list, so results appear as companies finish.
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  })
  const running = run.data?.running ?? false
  const refresh = () => client.invalidateQueries({ queryKey: keys.watchlist })

  // Every job per company (by name, plus the card's new matches), for "All jobs from ...".
  const allJobs = useJobs()
  const byCompany = useMemo(() => {
    const map = new Map<string, Job[]>()
    for (const job of allJobs.data ?? []) {
      const name = job.company?.trim().toLowerCase()
      if (!name) continue
      map.set(name, [...(map.get(name) ?? []), job])
    }
    return map
  }, [allJobs.data])
  const jobsOf = (c: WatchlistCompany): Job[] => {
    const own = byCompany.get(c.company.trim().toLowerCase()) ?? []
    const ids = new Set(own.map((j) => j.id))
    const extra = (allJobs.data ?? []).filter(
      (j) => c.last_new_job_ids.includes(j.id) && !ids.has(j.id),
    )
    return [...own, ...extra]
  }

  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(
      () => void client.invalidateQueries({ queryKey: keys.watchlist }),
      3000,
    )
    return () => {
      window.clearInterval(timer)
      // One last refresh when the run ends, for the final results.
      void client.invalidateQueries({ queryKey: keys.watchlist })
    }
  }, [running, client])

  const [company, setCompany] = useState('')
  const [url, setUrl] = useState('')
  const [ats, setAts] = useState<AtsKind | null>(null)
  const [filter, setFilter] = useState<Filter>('all')

  // /watchlist#company-12 (from the command bar): scroll to that company and flash it.
  const { hash } = useLocation()
  const loaded = list.isSuccess
  useEffect(() => {
    if (!loaded || !hash.startsWith('#company-')) return
    const row = document.getElementById(hash.slice(1))
    if (!row) return
    row.scrollIntoView({ behavior: 'smooth', block: 'center' })
    row.classList.add('flash')
    const timer = window.setTimeout(() => row.classList.remove('flash'), 1600)
    return () => window.clearTimeout(timer)
  }, [hash, loaded])

  const add = useMutation({
    mutationFn: () =>
      api.addCompany({
        company: company.trim(),
        careers_url: url.trim() || null,
        ats: ats ?? guessAts(url),
      }),
    onSuccess: () => {
      toast.success(`${company.trim()} added to the watchlist.`)
      setCompany('')
      setUrl('')
      setAts(null)
      void refresh()
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const startRun = useMutation({
    mutationFn: (kind: 'check' | 'discover') =>
      kind === 'check' ? api.checkWatchlist(true) : api.discoverWatchlist(),
    onSuccess: (_, kind) => {
      toast.success(
        kind === 'check'
          ? 'Checking all companies. New matches appear on the board.'
          : 'Looking up careers links. This takes a few minutes.',
      )
      void client.invalidateQueries({ queryKey: RUN_KEY })
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  const companies = useMemo(() => list.data ?? [], [list.data])
  const counts = useMemo(
    () => ({
      matches: companies.filter((c) => c.last_new_job_ids.length > 0).length,
      manual: companies.filter((c) => c.last_status === 'manual').length,
      problems: companies.filter((c) => c.last_status === 'error').length,
      noLink: companies.filter((c) => !c.careers_url).length,
    }),
    [companies],
  )
  const shown = companies.filter((c) => {
    if (filter === 'matches') return c.last_new_job_ids.length > 0
    if (filter === 'manual') return c.last_status === 'manual'
    if (filter === 'problems') return c.last_status === 'error'
    if (filter === 'no-link') return !c.careers_url
    return true
  })

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="font-mono text-[11px] tracking-[0.25em] text-accent uppercase">Watchlist</p>
          <h1 className="mt-1 font-display text-3xl font-semibold tracking-tight text-ink-50">
            Dream companies
          </h1>
          <p className="mt-1 max-w-xl text-sm text-ink-400">
            Checked every morning. Jobs that match your targets land on the board as new; nothing
            starts on its own.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {counts.noLink + counts.manual > 0 && (
            <Button
              variant="secondary"
              loading={startRun.isPending && startRun.variables === 'discover'}
              disabled={running}
              onClick={() => startRun.mutate('discover')}
            >
              <Search aria-hidden /> Find careers links ({counts.noLink + counts.manual})
            </Button>
          )}
          <Button
            variant="primary"
            loading={startRun.isPending && startRun.variables === 'check'}
            disabled={running || companies.length === 0}
            onClick={() => startRun.mutate('check')}
          >
            <RefreshCw aria-hidden className={running ? 'animate-spin' : undefined} />
            {running ? 'Running…' : 'Check all now'}
          </Button>
        </div>
      </div>

      <JobAgencyPanel />

      <Panel>
        <PanelTitle>Add a company</PanelTitle>
        <form
          className="grid gap-3 sm:grid-cols-[1fr_1.6fr_auto_auto] sm:items-end"
          onSubmit={(e) => {
            e.preventDefault()
            add.mutate()
          }}
        >
          <div>
            <label htmlFor="wl-company" className="mb-1 block text-xs text-ink-400">
              Company
            </label>
            <Input
              id="wl-company"
              value={company}
              onChange={(e) => setCompany(e.target.value)}
              placeholder="Lumora Audio"
            />
          </div>
          <div>
            <label htmlFor="wl-url" className="mb-1 block text-xs text-ink-400">
              Careers page URL (optional)
            </label>
            <Input
              id="wl-url"
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="Leave empty to look it up"
            />
          </div>
          <div>
            <label htmlFor="wl-ats" className="mb-1 block text-xs text-ink-400">
              Source
            </label>
            <select
              id="wl-ats"
              value={ats ?? guessAts(url)}
              onChange={(e) => setAts(e.target.value as AtsKind)}
              className="h-9 rounded-lg border border-ink-700 bg-ink-950/60 px-2 text-sm text-ink-100 focus-visible:border-accent/60 focus-visible:outline-none"
            >
              {ATS.map((a) => (
                <option key={a.value} value={a.value}>
                  {a.label}
                </option>
              ))}
            </select>
          </div>
          <Button
            type="submit"
            variant="primary"
            loading={add.isPending}
            disabled={!company.trim() || (url.trim() !== '' && !isUrl(url))}
          >
            <Plus aria-hidden /> Add
          </Button>
        </form>
      </Panel>

      {companies.length > 0 && (
        <div role="tablist" aria-label="Filter companies" className="flex flex-wrap gap-2">
          {(
            [
              ['all', `All (${companies.length})`],
              ['matches', `New matches (${counts.matches})`],
              ['manual', `Check yourself (${counts.manual})`],
              ['problems', `Problems (${counts.problems})`],
              ['no-link', `No careers link (${counts.noLink})`],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              role="tab"
              aria-selected={filter === value}
              onClick={() => setFilter(value)}
              className={`rounded-full border px-3 py-1 text-xs transition-colors ${
                filter === value
                  ? 'border-accent/50 bg-accent/10 text-accent'
                  : 'border-ink-700 text-ink-400 hover:text-ink-100'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      )}

      {list.isPending && <Skeleton className="h-40" />}
      {list.isError && (
        <ErrorState message={errorMessage(list.error)} onRetry={() => void list.refetch()} />
      )}
      {list.data?.length === 0 && (
        <EmptyState title="No companies yet">
          Add the companies whose careers pages you want watched.
        </EmptyState>
      )}
      {shown.length > 0 && (
        <ul className="divide-y divide-ink-800 rounded-xl border border-ink-800 bg-ink-900/50">
          {shown.map((c) => (
            <CompanyRow
              key={c.id}
              company={c}
              jobs={jobsOf(c)}
              running={running}
              onChange={refresh}
            />
          ))}
        </ul>
      )}
      {companies.length > 0 && shown.length === 0 && (
        <p className="text-center text-sm text-ink-500">Nothing in this filter.</p>
      )}
    </div>
  )
}

function LastCheck({ company: c }: { company: WatchlistCompany }) {
  if (!c.careers_url) return <Badge tone="warn">no careers link</Badge>
  if (!c.last_checked_at) return <span className="text-xs text-ink-500">Never checked</span>
  const when = `Checked ${timeAgo(c.last_checked_at)}`
  if (c.last_status === 'manual') return <Badge tone="cue">check yourself</Badge>
  if (c.last_status === 'error')
    return (
      <span className="text-xs text-rose-300" title={c.last_error ?? undefined}>
        {when} · failed
      </span>
    )
  return (
    <span className="text-xs text-ink-500">
      {when} · {c.last_found ?? 0} postings
      {c.last_matched != null && (
        <span className={c.last_matched > 0 ? 'text-ink-300' : undefined}>
          {' '}
          · {c.last_matched} match your rules
        </span>
      )}
    </span>
  )
}

function CompanyRow({
  company: c,
  jobs,
  running,
  onChange,
}: {
  company: WatchlistCompany
  jobs: Job[]
  running: boolean
  onChange: () => Promise<unknown>
}) {
  const [editing, setEditing] = useState(false)
  const [listing, setListing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [link, setLink] = useState(c.careers_url ?? '')
  const done = () => void onChange()

  const check = useMutation({
    mutationFn: () => api.checkCompany(c.id),
    onSuccess: (r) => {
      if (r.status === 'ok')
        toast.success(
          `${c.company}: ${r.found} postings, ${r.matched} match, ${r.created.length} new.`,
        )
      else toast.error(`${c.company}: ${r.error ?? 'check failed'}`)
      done()
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const discover = useMutation({
    mutationFn: () => api.discoverCompany(c.id),
    onSuccess: (r) => {
      toast.success(`${c.company}: found ${r.careers_url}`)
      done()
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const save = useMutation({
    mutationFn: () => api.updateCompany(c.id, { careers_url: link.trim() }),
    onSuccess: () => {
      setEditing(false)
      done()
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const toggle = useMutation({
    mutationFn: () => api.updateCompany(c.id, { active: !c.active }),
    onSuccess: done,
    onError: (e) => toast.error(errorMessage(e)),
  })
  const remove = useMutation({
    mutationFn: () => api.removeCompany(c.id),
    onSuccess: () => {
      setConfirming(false)
      toast.success(`Removed ${c.company} from the watchlist.`)
      done()
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  return (
    <li id={`company-${c.id}`} className="px-4 py-3 transition-colors">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink-50">
            {c.company}
            {c.careers_url && <Badge>{ATS.find((a) => a.value === c.ats)?.label}</Badge>}
            {!c.active && <Badge tone="warn">paused</Badge>}
            {c.locations && <span className="text-xs font-normal text-ink-500">{c.locations}</span>}
          </p>
          {c.careers_url && !editing && (
            <a
              href={c.careers_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex max-w-full items-center gap-1 truncate text-xs text-ink-400 hover:text-accent"
            >
              {c.careers_url} <ExternalLink className="size-3 shrink-0" aria-hidden />
            </a>
          )}
        </div>
        <LastCheck company={c} />
        {c.last_status === 'manual' && (
          <Button
            size="sm"
            variant="ghost"
            loading={discover.isPending}
            disabled={running}
            onClick={() => discover.mutate()}
          >
            <Search aria-hidden /> Find another link
          </Button>
        )}
        {c.careers_url ? (
          <Button
            size="sm"
            variant="secondary"
            loading={check.isPending}
            disabled={running}
            onClick={() => check.mutate()}
          >
            <Radar aria-hidden /> Check now
          </Button>
        ) : (
          <Button
            size="sm"
            variant="secondary"
            loading={discover.isPending}
            disabled={running}
            onClick={() => discover.mutate()}
          >
            <Search aria-hidden /> Find link
          </Button>
        )}
        <Button
          size="icon"
          variant="ghost"
          aria-label={`Edit the careers link of ${c.company}`}
          onClick={() => setEditing((v) => !v)}
        >
          <Pencil aria-hidden />
        </Button>
        <Button size="sm" variant="ghost" onClick={() => toggle.mutate()}>
          {c.active ? 'Pause' : 'Resume'}
        </Button>
        <Button
          size="icon"
          variant="ghost"
          aria-label={`Remove ${c.company}`}
          onClick={() => setConfirming(true)}
        >
          <Trash2 aria-hidden />
        </Button>
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Remove ${c.company}?`}
        description="It leaves the watchlist and data/watchlist.yaml, so it is not checked again. Jobs already found for it stay on the board."
        confirmLabel="Remove"
        danger
        loading={remove.isPending}
        onConfirm={() => remove.mutate()}
      />

      {editing && (
        <form
          className="mt-2 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <Input
            aria-label={`Careers link of ${c.company}`}
            type="url"
            value={link}
            onChange={(e) => setLink(e.target.value)}
            placeholder="https://jobs.ashbyhq.com/company"
          />
          <Button type="submit" size="sm" loading={save.isPending} disabled={!isUrl(link)}>
            Save
          </Button>
        </form>
      )}

      {c.last_status === 'error' && c.last_error && (
        <p className="mt-1 text-xs text-rose-300/90">{c.last_error}</p>
      )}
      {c.last_status === 'manual' && c.last_error && (
        <p className="mt-1 text-xs text-cue-200/80">{c.last_error}</p>
      )}
      {(c.last_new_job_ids.length > 0 || jobs.length > 0) && (
        <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-300">
          {c.last_new_job_ids.length > 0 && (
            <>
              <span className="text-accent">
                {c.last_new_job_ids.length} new{' '}
                {c.last_new_job_ids.length === 1 ? 'match' : 'matches'}:
              </span>
              {c.last_new_job_ids.slice(0, SHOWN_IDS).map((id) => (
                <Link key={id} to={`/jobs/${id}`} className="underline hover:text-accent">
                  #{id}
                </Link>
              ))}
              {c.last_new_job_ids.length > SHOWN_IDS && (
                <span className="text-ink-500">+{c.last_new_job_ids.length - SHOWN_IDS} more</span>
              )}
            </>
          )}
          {jobs.length > 0 && (
            <button
              type="button"
              onClick={() => setListing(true)}
              className="rounded text-ink-400 underline-offset-2 hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-accent"
            >
              {c.last_new_job_ids.length > 0 ? '· ' : ''}All jobs from {c.company} ({jobs.length})
            </button>
          )}
        </p>
      )}
      <CompanyJobsDialog company={c.company} jobs={jobs} open={listing} onOpenChange={setListing} />
    </li>
  )
}
