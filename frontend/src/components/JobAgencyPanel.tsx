import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Landmark, RefreshCw } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { toast } from 'sonner'
import { errorMessage, keys } from '../hooks/useJobs'
import { api } from '../lib/api'
import { timeAgo } from '../lib/utils'
import { Button } from './ui/button'
import { Badge, Panel, PanelTitle, Skeleton } from './ui/misc'

const BA_KEY = ['sources', 'arbeitsagentur'] as const

/** The Bundesagentur für Arbeit search: what it looks for, its last run, and a button
 *  to run it now. Its queries live in data/targets.yaml. */
export function JobAgencyPanel() {
  const client = useQueryClient()
  const state = useQuery({
    queryKey: BA_KEY,
    queryFn: api.baSearch,
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  })
  const running = state.data?.running ?? false

  // When a run ends, refresh the board so its new jobs appear.
  const wasRunning = useRef(false)
  useEffect(() => {
    if (wasRunning.current && !running) {
      void client.invalidateQueries({ queryKey: keys.jobs })
    }
    wasRunning.current = running
  }, [running, client])

  const run = useMutation({
    mutationFn: api.runBaSearch,
    onSuccess: (data) => {
      client.setQueryData(BA_KEY, data)
      toast.success('Searching the job agency. New matches appear on the board.')
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  if (state.isPending) return <Skeleton className="h-28" />
  if (state.isError || !state.data) return null
  const s = state.data

  return (
    <Panel aria-label="Job agency search">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <PanelTitle>
            <Landmark aria-hidden className="mr-1.5 inline size-3.5 align-[-2px]" />
            Job agency search
          </PanelTitle>
          <p className="mt-1 text-sm text-ink-400">
            Bundesagentur für Arbeit, jobs from the last {s.days} days within {s.radius_km} km of{' '}
            {s.locations.join(', ') || 'anywhere'}, plus home-office jobs in Germany. Runs with the
            daily check.
          </p>
        </div>
        <Button
          variant="secondary"
          loading={run.isPending}
          disabled={running || !s.enabled}
          onClick={() => run.mutate()}
        >
          <RefreshCw aria-hidden className={running ? 'animate-spin' : undefined} />
          {running ? 'Searching…' : 'Search now'}
        </Button>
      </div>

      {s.enabled ? (
        <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Search words">
          {s.queries.map((q) => (
            <li
              key={q}
              className="rounded-full border border-ink-700 px-2 py-0.5 text-xs text-ink-300"
            >
              {q}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-sm text-ink-400">
          Turned off. Set <code className="font-mono text-ink-200">arbeitsagentur.enabled</code> in
          data/targets.yaml.
        </p>
      )}

      <p className="mt-3 text-xs text-ink-500" aria-live="polite">
        {s.last_run_at ? (
          <>
            Last search {timeAgo(s.last_run_at)}: {s.last_found ?? 0} found, {s.last_matched ?? 0}{' '}
            match your targets,{' '}
            <span className={s.last_new_job_ids.length ? 'text-accent' : undefined}>
              {s.last_new_job_ids.length} new
            </span>
            {s.last_error && (
              <Badge tone="danger" className="ml-2">
                {s.last_error}
              </Badge>
            )}
          </>
        ) : (
          'Not searched since the backend started.'
        )}
      </p>
    </Panel>
  )
}
