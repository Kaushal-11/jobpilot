import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  CircleAlert,
  ExternalLink,
  History,
  Lock,
  MessagesSquare,
  Plus,
  RotateCcw,
  Save,
  TriangleAlert,
} from 'lucide-react'
import { type ReactNode, useEffect, useMemo, useState } from 'react'
import { Link, useBlocker, useParams } from 'react-router'
import { toast } from 'sonner'
import { CvChat } from '../components/cv/CvChat'
import { FieldEditor } from '../components/cv/FieldEditor'
import { RewritePanel } from '../components/cv/RewritePanel'
import { VersionsDialog } from '../components/cv/VersionsDialog'
import { Button } from '../components/ui/button'
import { ConfirmDialog } from '../components/ui/confirm'
import { Badge, EmptyState, ErrorState, Kbd, Panel, Skeleton } from '../components/ui/misc'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs'
import { ApiError, api, fileUrl } from '../lib/api'
import { errorMessage, keys, useJob } from '../hooks/useJobs'
import { checkFor, CV_SOURCE_LABEL, sameContent, setField, cvKey } from '../lib/cvEditor'
import { jobCompany, jobTitle } from '../lib/status'
import type { CvCheckReport, CvContent, CvState } from '../lib/types'
import { cn, timeAgo } from '../lib/utils'

function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(value), ms)
    return () => window.clearTimeout(t)
  }, [value, ms])
  return debounced
}

function Section({
  title,
  aside,
  children,
}: {
  title: ReactNode
  aside?: ReactNode
  children: ReactNode
}) {
  return (
    <Panel className="p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="legend !text-ink-300">{title}</h2>
        {aside}
      </div>
      <div className="space-y-3">{children}</div>
    </Panel>
  )
}

function Locked({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-center gap-1.5 text-xs text-ink-500" title="Fixed by the LaTeX rules">
      <Lock className="size-3" aria-hidden /> {children}
    </p>
  )
}

export function CvEditorPage() {
  const id = Number(useParams().id)
  const job = useJob(id)
  const cv = useQuery({ queryKey: cvKey(id), queryFn: () => api.cv(id), retry: false })

  if (cv.isError) {
    const notReady = cv.error instanceof ApiError && cv.error.status === 409
    return (
      <div className="space-y-4">
        <BackLink id={id} />
        {notReady ? (
          <EmptyState title="The CV cannot be edited right now">
            {errorMessage(cv.error)}
          </EmptyState>
        ) : (
          <ErrorState message={errorMessage(cv.error)} onRetry={() => void cv.refetch()} />
        )}
      </div>
    )
  }
  if (!cv.data) {
    return (
      <div className="space-y-4" aria-busy>
        <Skeleton className="h-16 w-2/3" />
        <Skeleton className="h-[60vh]" />
      </div>
    )
  }
  const title = job.data ? `${jobTitle(job.data)} · ${jobCompany(job.data)}` : `Job #${id}`
  // A save or restore brings a new version: the editor starts again from it.
  return <Editor key={cv.data.version.number} jobId={id} state={cv.data} title={title} />
}

function BackLink({ id }: { id: number }) {
  return (
    <Link
      to={`/jobs/${id}`}
      className="inline-flex items-center gap-1.5 text-sm text-ink-400 hover:text-ink-100 focus-visible:outline-2 focus-visible:outline-accent"
    >
      <ArrowLeft className="size-4" aria-hidden /> Back to the job
    </Link>
  )
}

function Editor({ jobId, state, title }: { jobId: number; state: CvState; title: string }) {
  const client = useQueryClient()
  const [draft, setDraft] = useState<CvContent>(state.content)
  const [source, setSource] = useState<'manual' | 'rewrite' | 'chat'>('manual')
  const [rewriting, setRewriting] = useState<string | null>(null)
  const [versionsOpen, setVersionsOpen] = useState(false)
  const dirty = !sameContent(draft, state.content)

  // Live checks on the draft, a moment after typing stops.
  const debounced = useDebounced(draft, 400)
  const live = useQuery({
    queryKey: ['cv', jobId, 'check', debounced],
    queryFn: () => api.checkCv(jobId, debounced),
    enabled: !sameContent(debounced, state.content),
    placeholderData: keepPreviousData,
  })
  const checks: CvCheckReport =
    sameContent(debounced, state.content) || !live.data ? state.checks : live.data

  const verbCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const c of Object.values(checks.fields)) {
      if (c.verb) counts.set(c.verb, (counts.get(c.verb) ?? 0) + 1)
    }
    return counts
  }, [checks])

  const showState = (next: CvState) => {
    client.setQueryData(cvKey(jobId), next)
    void client.invalidateQueries({ queryKey: keys.job(jobId) })
    void client.invalidateQueries({ queryKey: keys.jobs })
    void client.invalidateQueries({ queryKey: keys.events(jobId) })
  }
  const save = useMutation({
    mutationFn: () => api.saveCv(jobId, draft, source),
    onSuccess: (next) => {
      const pages = next.pages === 1 ? '1 page' : `${next.pages ?? '?'} pages`
      if (next.version.passed)
        toast.success(`Saved v${next.version.number}: ${pages}, all checks pass.`)
      else
        toast.warning(`Saved v${next.version.number}: ${pages}.`, {
          description: `${next.version.problems.length} problem(s) left. They are listed at the top.`,
        })
      showState(next)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  // Ctrl+S saves and compiles.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (dirty && !save.isPending) save.mutate()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [dirty, save])

  // Unsaved edits are never lost by accident.
  useEffect(() => {
    if (!dirty) return
    const onUnload = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', onUnload)
    return () => window.removeEventListener('beforeunload', onUnload)
  }, [dirty])
  // Leaving the page inside the app asks first (the browser asks on reload or close).
  const blocker = useBlocker(dirty && !save.isPending)

  const edit = (key: string, text: string) => setDraft((d) => setField(d, key, text))
  const editBullets = (
    kind: 'project' | 'experience',
    index: number,
    fn: (b: string[]) => string[],
  ) =>
    setDraft((d) => {
      const next: CvContent = structuredClone(d)
      const owner = kind === 'project' ? next.projects[index] : next.experiences[index]
      owner.bullets = fn(owner.bullets)
      return next
    })

  const field = (key: string, label: string, value: string, extra?: { onRemove?: () => void }) => {
    const check = checkFor(checks, key)
    return (
      <FieldEditor
        key={key}
        fieldKey={key}
        label={label}
        value={value}
        onChange={(t) => edit(key, t)}
        check={check}
        duplicateVerb={Boolean(check.verb && (verbCounts.get(check.verb) ?? 0) > 1)}
        onRewrite={() => setRewriting((k) => (k === key ? null : key))}
        rewriting={rewriting === key}
        onRemove={extra?.onRemove}
      >
        {rewriting === key && (
          <RewritePanel
            jobId={jobId}
            fieldKey={key}
            current={value}
            content={draft}
            onPick={(text) => {
              edit(key, text)
              setSource('rewrite')
              setRewriting(null)
            }}
          />
        )}
      </FieldEditor>
    )
  }

  const pdfSrc = state.pdf ? `${fileUrl(jobId, state.pdf)}?v=${state.version.number}` : null
  const errorCount = checks.errors

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <BackLink id={jobId} />
          <h1 className="mt-2 truncate font-display text-3xl font-bold tracking-tight text-ink-50">
            Edit CV
          </h1>
          <p className="mt-1 truncate text-sm text-ink-400">
            {title} · {state.language.toUpperCase()} · changes stay in this job's CV only
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={errorCount ? 'danger' : 'accent'}>
            {errorCount ? `${errorCount} to fix` : 'All rules pass'}
          </Badge>
          {dirty && <Badge tone="cue">Unsaved</Badge>}
          <Button onClick={() => setVersionsOpen(true)}>
            <History aria-hidden /> v{state.version.number}
          </Button>
          {dirty && (
            <Button
              variant="ghost"
              onClick={() => {
                setDraft(state.content)
                setSource('manual')
              }}
            >
              <RotateCcw aria-hidden /> Discard
            </Button>
          )}
          <Button
            variant="primary"
            onClick={() => save.mutate()}
            disabled={!dirty}
            loading={save.isPending}
          >
            <Save aria-hidden /> Save & compile <Kbd>Ctrl S</Kbd>
          </Button>
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)]">
        <div className="space-y-4">
          {(checks.problems.length > 0 || checks.warnings.length > 0) && (
            <Panel className="space-y-1.5 border-rose-500/25 p-4" aria-label="Whole-CV checks">
              {checks.problems.map((p) => (
                <p key={p} className="flex gap-2 text-sm text-rose-200">
                  <CircleAlert className="mt-0.5 size-4 shrink-0 text-rose-400" aria-hidden /> {p}
                </p>
              ))}
              {checks.warnings.map((w) => (
                <p key={w} className="flex gap-2 text-sm text-amber-200/90">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0 text-amber-300" aria-hidden />{' '}
                  {w}
                </p>
              ))}
            </Panel>
          )}

          <Section title="Role line">{field('role', 'Role line', draft.role)}</Section>

          {draft.projects.map((p, i) => {
            const words = checks.projects.find((w) => w.index === i)
            const slotOne = p.kind === 'JD-specific' || p.kind === 'placeholder'
            const name = slotOne ? `Slot 1 · ${p.name}` : p.name
            if (p.removed) {
              return (
                <Section key={`p${i}`} title={`Slot 1 removed`}>
                  <p className="text-sm text-ink-400">
                    "{p.name}" is left out. Its space goes to experience and skills.
                  </p>
                  <Button
                    size="sm"
                    onClick={() =>
                      setDraft((d) => {
                        const next = structuredClone(d)
                        next.projects[i].removed = false
                        return next
                      })
                    }
                  >
                    <RotateCcw aria-hidden /> Put it back
                  </Button>
                </Section>
              )
            }
            return (
              <Section
                key={`p${i}`}
                title={name}
                aside={
                  <>
                    {p.kind === 'placeholder' && <Badge tone="danger">placeholder, not real</Badge>}
                    {words && (
                      <Badge
                        tone={
                          words.words < words.low || words.words > words.high ? 'warn' : 'neutral'
                        }
                        className="ml-auto"
                      >
                        {words.words} / {words.low}-{words.high} words
                      </Badge>
                    )}
                    {slotOne && (
                      <button
                        type="button"
                        onClick={() =>
                          setDraft((d) => {
                            const next = structuredClone(d)
                            next.projects[i].removed = true
                            return next
                          })
                        }
                        className={cn(
                          'text-xs text-ink-500 hover:text-rose-300 focus-visible:outline-2 focus-visible:outline-accent',
                          !words && 'ml-auto',
                        )}
                      >
                        Remove slot 1
                      </button>
                    )}
                  </>
                }
              >
                {slotOne ? (
                  field(`project.${i}.name`, 'Project name', p.name)
                ) : (
                  <Locked>The {p.kind} project keeps its name.</Locked>
                )}
                {field(`project.${i}.tech`, `${p.kind} tech line`, p.tech)}
                {p.bullets.map((b, j) =>
                  field(
                    `project.${i}.bullet.${j}`,
                    `${p.kind === 'JD-specific' ? 'Slot 1' : p.kind} bullet ${j + 1}`,
                    b,
                    {
                      onRemove:
                        p.bullets.length > 1
                          ? () =>
                              editBullets('project', i, (list) => list.filter((_, k) => k !== j))
                          : undefined,
                    },
                  ),
                )}
                <AddBullet onClick={() => editBullets('project', i, (list) => [...list, ''])} />
              </Section>
            )
          })}

          {draft.experiences.map((e, i) => (
            <Section key={`e${i}`} title={`${e.role} · ${e.org}`}>
              <Locked>
                {e.dates} · {e.location}: role, organisation, dates and place stay as they are.
              </Locked>
              {field(`experience.${i}.tech`, `${e.role} tech line`, e.tech)}
              {e.bullets.map((b, j) =>
                field(`experience.${i}.bullet.${j}`, `${e.role} bullet ${j + 1}`, b, {
                  onRemove:
                    e.bullets.length > 1
                      ? () => editBullets('experience', i, (list) => list.filter((_, k) => k !== j))
                      : undefined,
                }),
              )}
              <AddBullet onClick={() => editBullets('experience', i, (list) => [...list, ''])} />
            </Section>
          ))}

          <Section title="Skills">
            {draft.skills.map((s, i) =>
              s.locked ? (
                <div key={s.label}>
                  <p className="mb-1 text-xs font-medium text-ink-300">{s.label}</p>
                  <Locked>{s.items}</Locked>
                </div>
              ) : (
                <div key={s.label}>
                  <p className="mb-1 text-xs font-medium text-ink-300">{s.label}</p>
                  {field(`skill.${i}`, `Skills: ${s.label}`, s.items)}
                </div>
              ),
            )}
          </Section>
        </div>

        <aside className="xl:sticky xl:top-20 xl:self-start">
          <Tabs defaultValue="preview">
            <TabsList aria-label="Preview and chat">
              <TabsTrigger value="preview">Preview</TabsTrigger>
              <TabsTrigger value="chat">
                <MessagesSquare className="size-3.5" aria-hidden /> Chat
              </TabsTrigger>
            </TabsList>
            <TabsContent value="preview">
              <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-ink-400">
                <Badge tone={state.pages === 1 ? 'neutral' : 'danger'}>
                  {state.pages ?? '?'} page{state.pages === 1 ? '' : 's'}
                </Badge>
                <span>
                  v{state.version.number} · {CV_SOURCE_LABEL[state.version.source]} ·{' '}
                  {timeAgo(state.version.created_at)}
                </span>
                {dirty && <span className="text-cue-300">Save to see your edits here</span>}
                {pdfSrc && (
                  <a
                    href={pdfSrc}
                    target="_blank"
                    rel="noreferrer"
                    className="ml-auto inline-flex items-center gap-1 hover:text-ink-100"
                  >
                    Open <ExternalLink className="size-3" aria-hidden />
                  </a>
                )}
              </div>
              {pdfSrc ? (
                <iframe
                  title="CV preview"
                  src={`${pdfSrc}#view=FitH&toolbar=0`}
                  className="h-[70vh] min-h-[28rem] w-full rounded-xl border border-ink-800 bg-white"
                />
              ) : (
                <EmptyState title="No PDF yet">Save to compile the CV.</EmptyState>
              )}
            </TabsContent>
            <TabsContent value="chat">
              <CvChat
                jobId={jobId}
                content={draft}
                onApply={(key, text) => {
                  edit(key, text)
                  setSource('chat')
                }}
              />
            </TabsContent>
          </Tabs>
        </aside>
      </div>

      <VersionsDialog
        key={state.version.number}
        jobId={jobId}
        open={versionsOpen}
        onOpenChange={setVersionsOpen}
        current={state.version.number}
        dirty={dirty}
        onRestored={showState}
      />
      <ConfirmDialog
        open={blocker.state === 'blocked'}
        onOpenChange={(open) => {
          if (!open && blocker.state === 'blocked') blocker.reset()
        }}
        title="Leave without saving?"
        description="You have unsaved CV edits. They are lost if you leave now."
        confirmLabel="Leave"
        danger
        onConfirm={() => blocker.proceed?.()}
      />
    </div>
  )
}

function AddBullet({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-1 rounded px-1 text-xs text-ink-500 hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
    >
      <Plus className="size-3.5" aria-hidden /> Add bullet
    </button>
  )
}
