import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import {
  BookOpen,
  Briefcase,
  Check,
  ChevronRight,
  Clock,
  GraduationCap,
  Hammer,
  Landmark,
  MapPin,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  ScanSearch,
  Sparkles,
  Type,
} from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { FitChart } from '../components/filters/FitChart'
import { Switch } from '../components/filters/Switch'
import { TagInput } from '../components/filters/TagInput'
import { Button } from '../components/ui/button'
import { Badge, ErrorState, Panel, Skeleton, Textarea } from '../components/ui/misc'
import { errorMessage, keys, useJobs } from '../hooks/useJobs'
import { api } from '../lib/api'
import { FILTER_KEY, FIT_PRESETS, fitScores, JOB_TYPE_HINT } from '../lib/filters'
import type { FilterConfig, FilterState } from '../lib/types'
import { cn, timeAgo } from '../lib/utils'

const TYPE_ICON: Record<string, ReactNode> = {
  werkstudent: <GraduationCap aria-hidden />,
  internship: <Briefcase aria-hidden />,
  thesis: <BookOpen aria-hidden />,
  part_time: <Clock aria-hidden />,
  full_time: <Landmark aria-hidden />,
  apprenticeship: <Hammer aria-hidden />,
}

function Card({
  icon,
  title,
  hint,
  children,
  aside,
}: {
  icon: ReactNode
  title: string
  hint?: ReactNode
  children: ReactNode
  aside?: ReactNode
}) {
  return (
    <Panel className="p-5">
      <div className="mb-4 flex items-start gap-3">
        <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-accent-soft text-accent [&_svg]:size-4">
          {icon}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="font-display text-base font-semibold text-ink-50">{title}</h2>
          {hint && <p className="mt-0.5 text-xs text-ink-400">{hint}</p>}
        </div>
        {aside}
      </div>
      {children}
    </Panel>
  )
}

/** Rules, then Claude, then the two lanes: the filter as three numbered steps. */
function HowItWorks({ state }: { state: FilterState }) {
  const steps = [
    {
      n: '1',
      title: 'Rules',
      text: 'Job type and years of experience, read from the title and the listing.',
      value: null,
    },
    {
      n: '2',
      title: 'Claude fit score',
      text: 'The rest are scored 0 to 100 against your CV and what you want.',
      value: state.pending ? `${state.pending} waiting` : 'Nothing waiting',
    },
    {
      n: '3',
      title: 'Kept or filtered out',
      text: 'Filtered jobs keep their reason. Restore any of them from the board.',
      value: `${state.kept} kept · ${state.filtered_out} out`,
    },
  ]
  return (
    <ol className="grid gap-3 md:grid-cols-3">
      {steps.map((s, i) => (
        <li
          key={s.n}
          className="relative flex gap-3 rounded-xl border border-ink-800 bg-ink-900/60 p-3.5"
        >
          <span className="grid size-6 shrink-0 place-items-center rounded-full border border-accent/40 font-mono text-[11px] text-accent">
            {s.n}
          </span>
          <div className="min-w-0">
            <p className="text-sm font-medium text-ink-100">{s.title}</p>
            <p className="mt-0.5 text-xs leading-relaxed text-ink-400">{s.text}</p>
            {s.value && <p className="mt-1.5 font-mono text-[11px] text-ink-300">{s.value}</p>}
          </div>
          {i < steps.length - 1 && (
            <ChevronRight
              aria-hidden
              className="absolute top-1/2 -right-3 z-10 hidden size-4 -translate-y-1/2 text-ink-600 md:block"
            />
          )}
        </li>
      ))}
    </ol>
  )
}

function RunPanel({
  state,
  dirty,
  onRun,
  busy,
}: {
  state: FilterState
  dirty: boolean
  onRun: (refilter: boolean) => void
  busy: boolean
}) {
  return (
    <Panel className="p-5">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="font-display text-base font-semibold text-ink-50">Run the filter</h2>
        {state.running && (
          <Badge tone="accent">
            <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-accent" />
            running
          </Badge>
        )}
      </div>
      <dl className="grid grid-cols-3 gap-2 text-center">
        {(
          [
            ['Waiting', state.pending, 'text-ink-50'],
            ['Kept', state.kept, 'text-accent'],
            ['Filtered', state.filtered_out, 'text-amber-300'],
          ] as const
        ).map(([label, value, tone]) => (
          <div key={label} className="rounded-lg border border-ink-800 bg-ink-950/40 py-3">
            <dd className={cn('font-display text-2xl font-bold tabular-nums', tone)}>{value}</dd>
            <dt className="legend mt-1 !text-[9px]">{label}</dt>
          </div>
        ))}
      </dl>
      <div className="mt-4 space-y-2">
        <Button
          variant="primary"
          className="w-full"
          onClick={() => onRun(false)}
          disabled={busy || dirty || state.pending === 0}
          title={dirty ? 'Save your changes first' : undefined}
        >
          <Play aria-hidden /> Filter waiting jobs ({state.pending})
        </Button>
        <Button
          className="w-full"
          onClick={() => onRun(true)}
          disabled={busy || dirty}
          title="Decide again for every job the filter decided. Jobs you restored stay."
        >
          <RefreshCw aria-hidden /> Filter all again
        </Button>
        {dirty && (
          <p className="text-center text-[11px] text-cue-300">
            Save first to run with the new settings.
          </p>
        )}
      </div>
      {state.last_run_at && (
        <p className="mt-4 border-t border-ink-800 pt-3 text-xs text-ink-400">
          Last run {timeAgo(state.last_run_at)}: kept {state.last_kept}, filtered out{' '}
          {state.last_filtered}
          {state.last_unscored ? `, ${state.last_unscored} not scored yet` : ''}.
        </p>
      )}
      {state.last_paused && (
        <p role="status" className="mt-2 text-xs text-amber-300">
          Paused: {state.last_paused}
        </p>
      )}
      <p className="mt-3 text-xs text-ink-500">
        New jobs from alerts, the watchlist and the job agency are filtered on their own once their
        page is read. Jobs you paste are never filtered.{' '}
        <Link to="/" className="text-accent hover:underline">
          See the board
        </Link>
      </p>
    </Panel>
  )
}

export function FiltersPage() {
  const client = useQueryClient()
  const query = useQuery({
    queryKey: FILTER_KEY,
    queryFn: api.filter,
    refetchInterval: (q) => (q.state.data?.running ? 2000 : false),
  })

  // When a run ends, the board has new decisions to show.
  const wasRunning = useRef(false)
  useEffect(() => {
    const running = query.data?.running ?? false
    if (wasRunning.current && !running) void client.invalidateQueries({ queryKey: keys.jobs })
    wasRunning.current = running
  }, [query.data?.running, client])

  if (query.isError) {
    return <ErrorState message={errorMessage(query.error)} onRetry={() => void query.refetch()} />
  }
  if (!query.data) {
    return (
      <div className="space-y-6" aria-busy>
        <Skeleton className="h-20 w-2/3" />
        <Skeleton className="h-96" />
      </div>
    )
  }
  // A save changes the saved config, which starts the form again from it.
  return <FiltersForm key={JSON.stringify(query.data.config)} state={query.data} />
}

const BELOW_LINE = [
  [true, 'Move to Filtered out', 'Off the board, with the reason. Restore any time.'],
  [false, 'Keep in New with a note', 'They stay on the board, marked low fit.'],
] as const

function FiltersForm({ state }: { state: FilterState }) {
  const client = useQueryClient()
  const jobs = useJobs()
  const [draft, setDraft] = useState<FilterConfig>(state.config)
  const [advanced, setAdvanced] = useState(false)
  const dirty = JSON.stringify(draft) !== JSON.stringify(state.config)

  const save = useMutation({
    mutationFn: (config: FilterConfig) => api.saveFilter(config),
    onSuccess: (next) => {
      client.setQueryData(FILTER_KEY, next)
      toast.success('Filter settings saved.')
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const run = useMutation({
    mutationFn: (refilter: boolean) => api.runFilter(refilter),
    onSuccess: (next, refilter) => {
      client.setQueryData(FILTER_KEY, next)
      toast.success(refilter ? 'Filtering every job again.' : 'Filtering the waiting jobs.')
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  // Ctrl+S saves here too.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (dirty && draft.ai.length > 0 && !save.isPending) save.mutate(draft)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [dirty, draft, save])

  const settings = draft.filter
  const setSettings = (patch: Partial<FilterConfig['filter']>) =>
    setDraft({ ...draft, filter: { ...settings, ...patch } })
  const set = (patch: Partial<FilterConfig>) => setDraft({ ...draft, ...patch })
  const toggleType = (type: string) =>
    setSettings({
      job_types: settings.job_types.includes(type)
        ? settings.job_types.filter((t) => t !== type)
        : [...settings.job_types, type],
    })
  const scores = fitScores(jobs.data ?? [])

  return (
    <div className="relative space-y-6 pb-20">
      <div>
        <p className="legend !text-accent">Settings</p>
        <h1 className="mt-1 font-display text-4xl font-bold tracking-tight text-ink-50">Filters</h1>
        <p className="mt-1 max-w-2xl text-sm text-ink-400">
          Decide which found jobs reach your board. Changes apply the next time the filter runs.
        </p>
      </div>

      <HowItWorks state={state} />

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="space-y-5">
          <Card
            icon={<Briefcase />}
            title="Job types to keep"
            hint="Jobs of other types are filtered out by the rules, before Claude sees them."
          >
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {Object.entries(state.job_types).map(([value, label]) => {
                const on = settings.job_types.includes(value)
                return (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={on}
                    aria-label={label}
                    onClick={() => toggleType(value)}
                    className={cn(
                      'group flex items-start gap-3 rounded-xl border p-3 text-left transition-colors focus-visible:outline-2 focus-visible:outline-accent',
                      on
                        ? 'border-accent/50 bg-accent-soft'
                        : 'border-ink-800 bg-ink-950/30 hover:border-ink-600',
                    )}
                  >
                    <span
                      className={cn(
                        'mt-0.5 [&_svg]:size-4',
                        on ? 'text-accent' : 'text-ink-500 group-hover:text-ink-300',
                      )}
                    >
                      {TYPE_ICON[value] ?? <Briefcase aria-hidden />}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span
                        className={cn(
                          'block text-sm font-medium',
                          on ? 'text-ink-50' : 'text-ink-200',
                        )}
                      >
                        {label}
                      </span>
                      <span className="mt-0.5 block text-xs text-ink-500">
                        {JOB_TYPE_HINT[value]}
                      </span>
                    </span>
                    <span
                      aria-hidden
                      className={cn(
                        'grid size-4 shrink-0 place-items-center rounded border',
                        on ? 'border-accent bg-accent text-ink-950' : 'border-ink-600',
                      )}
                    >
                      {on && <Check className="size-3" strokeWidth={3} />}
                    </span>
                  </button>
                )
              })}
            </div>
            {settings.job_types.length === 0 && (
              <p className="mt-3 text-xs text-amber-300">
                No type selected: every job with a known type would be filtered out.
              </p>
            )}
          </Card>

          <Card
            icon={<Sparkles />}
            title="The work you want"
            hint="Claude reads this next to your CV to score each job. Plain words work best."
          >
            <Textarea
              aria-label="The work you want"
              rows={4}
              maxLength={1500}
              value={settings.looking_for}
              onChange={(e) => setSettings({ looking_for: e.target.value })}
            />
            <p className="mt-1 text-right font-mono text-[10px] text-ink-500">
              {settings.looking_for.length} / 1500
            </p>
          </Card>

          <Card
            icon={<ScanSearch />}
            title="How strict"
            hint="Jobs Claude scores below this line are filtered out."
            aside={
              <span className="font-display text-3xl font-bold text-ink-50 tabular-nums">
                {settings.min_fit}
              </span>
            }
          >
            <div className="flex flex-wrap gap-2" role="group" aria-label="Presets">
              {FIT_PRESETS.map((p) => (
                <button
                  key={p.label}
                  type="button"
                  aria-pressed={settings.min_fit === p.value}
                  onClick={() => setSettings({ min_fit: p.value })}
                  className={cn(
                    'rounded-lg border px-3 py-1.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-accent',
                    settings.min_fit === p.value
                      ? 'border-accent/50 bg-accent-soft'
                      : 'border-ink-800 hover:border-ink-600',
                  )}
                >
                  <span className="block text-sm text-ink-100">
                    {p.label} <span className="font-mono text-xs text-ink-500">{p.value}</span>
                  </span>
                  <span className="block text-[11px] text-ink-500">{p.hint}</span>
                </button>
              ))}
            </div>
            <input
              type="range"
              aria-label="Lowest fit to keep"
              min={0}
              max={100}
              step={5}
              value={settings.min_fit}
              onChange={(e) => setSettings({ min_fit: Number(e.target.value) })}
              className="mt-4 w-full accent-[var(--color-accent)]"
            />
            <div className="mt-3">
              <FitChart scores={scores} threshold={settings.min_fit} />
            </div>
            <fieldset className="mt-5">
              <legend className="text-sm font-medium text-ink-100">Jobs below the line</legend>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                {BELOW_LINE.map(([value, label, hint]) => (
                  <label
                    key={label}
                    className={cn(
                      'flex cursor-pointer gap-2.5 rounded-lg border p-3 transition-colors',
                      settings.auto_skip === value
                        ? 'border-accent/50 bg-accent-soft'
                        : 'border-ink-800 hover:border-ink-600',
                    )}
                  >
                    <input
                      type="radio"
                      name="auto_skip"
                      checked={settings.auto_skip === value}
                      onChange={() => setSettings({ auto_skip: value })}
                      className="mt-0.5 accent-[var(--color-accent)]"
                    />
                    <span>
                      <span className="block text-sm text-ink-100">{label}</span>
                      <span className="block text-xs text-ink-500">{hint}</span>
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
          </Card>

          <Card
            icon={<MapPin />}
            title="Places"
            hint="A job must name one of these cities or countries. Jobs anywhere else, remote jobs abroad included, go to Filtered out."
          >
            <div className="space-y-4">
              <TagInput
                label="Cities"
                value={draft.locations.cities}
                onChange={(cities) => set({ locations: { ...draft.locations, cities } })}
                placeholder="e.g. Nürnberg"
              />
              <TagInput
                label="Countries"
                value={draft.locations.countries}
                onChange={(countries) => set({ locations: { ...draft.locations, countries } })}
              />
              <Switch
                checked={draft.locations.remote_ok}
                onChange={(remote_ok) => set({ locations: { ...draft.locations, remote_ok } })}
                label="Remote jobs in these places"
                hint="A job that only says Remote waits until its page is read, then must name one of these places."
              />
            </div>
          </Card>

          <Card
            icon={<Landmark />}
            title="Job agency search"
            hint="The Bundesagentur für Arbeit search runs with the watchlist check."
          >
            <div className="space-y-4">
              <Switch
                checked={draft.ba_enabled}
                onChange={(ba_enabled) => set({ ba_enabled })}
                label="Search the job agency"
              />
              <div className={cn('space-y-4', !draft.ba_enabled && 'opacity-50')}>
                <TagInput
                  label="Searches"
                  value={draft.ba_queries}
                  onChange={(ba_queries) => set({ ba_queries })}
                  placeholder="e.g. Werkstudent KI"
                  tone="accent"
                />
                <TagInput
                  label="Search around"
                  value={draft.ba_locations}
                  onChange={(ba_locations) => set({ ba_locations })}
                />
              </div>
            </div>
          </Card>

          <Panel className="p-0">
            <button
              type="button"
              aria-expanded={advanced}
              onClick={() => setAdvanced((v) => !v)}
              className="flex w-full items-center gap-3 rounded-xl p-5 text-left focus-visible:outline-2 focus-visible:outline-accent"
            >
              <span className="grid size-8 place-items-center rounded-lg bg-ink-850 text-ink-300 [&_svg]:size-4">
                <Type />
              </span>
              <span className="flex-1">
                <span className="block font-display text-base font-semibold text-ink-50">
                  Title words
                </span>
                <span className="block text-xs text-ink-400">
                  The quick first pass on titles from alerts and searches. {draft.ai.length} AI
                  words, {draft.exclude.length} excluded.
                </span>
              </span>
              <ChevronRight
                aria-hidden
                className={cn('size-4 text-ink-500 transition-transform', advanced && 'rotate-90')}
              />
            </button>
            <AnimatePresence initial={false}>
              {advanced && (
                <motion.div
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: 'auto', opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  className="overflow-hidden"
                >
                  <div className="grid gap-4 border-t border-ink-800 p-5 sm:grid-cols-2">
                    <TagInput
                      label="AI words"
                      hint="One of these in the title is enough."
                      value={draft.ai}
                      onChange={(ai) => set({ ai })}
                      tone="accent"
                    />
                    <TagInput
                      label="Exclude words"
                      hint="Any of these drops the job at once."
                      value={draft.exclude}
                      onChange={(exclude) => set({ exclude })}
                      tone="danger"
                    />
                    <TagInput
                      label="Software words"
                      hint="Count only together with an entry-level word."
                      value={draft.software}
                      onChange={(software) => set({ software })}
                    />
                    <TagInput
                      label="Entry-level words"
                      value={draft.entry_level}
                      onChange={(entry_level) => set({ entry_level })}
                    />
                  </div>
                  {draft.ai.length === 0 && (
                    <p className="px-5 pb-4 text-xs text-rose-300">Keep at least one AI word.</p>
                  )}
                </motion.div>
              )}
            </AnimatePresence>
          </Panel>
        </div>

        <aside className="lg:sticky lg:top-20 lg:self-start">
          <RunPanel
            state={state}
            dirty={dirty}
            busy={state.running || run.isPending}
            onRun={(refilter) => run.mutate(refilter)}
          />
        </aside>
      </div>

      <AnimatePresence>
        {dirty && (
          <motion.div
            initial={{ y: 24, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 24, opacity: 0 }}
            className="fixed inset-x-0 bottom-4 z-30 mx-auto flex w-[min(36rem,calc(100vw-2rem))] items-center gap-3 rounded-xl border border-ink-700 bg-ink-900/95 px-4 py-2.5 shadow-2xl shadow-black/40 backdrop-blur"
            role="status"
          >
            <span aria-hidden className="size-2 rounded-full bg-cue-400" />
            <span className="flex-1 text-sm text-ink-200">Unsaved changes</span>
            <Button variant="ghost" size="sm" onClick={() => setDraft(state.config)}>
              <RotateCcw aria-hidden /> Discard
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => save.mutate(draft)}
              disabled={draft.ai.length === 0}
              loading={save.isPending}
            >
              <Save aria-hidden /> Save
            </Button>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
