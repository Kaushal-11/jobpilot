import { CircleCheck, CircleAlert, ExternalLink, PenLine } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { fileUrl, masterPdfUrl } from '../../lib/api'
import type { Job, TailorReport } from '../../lib/types'
import { cn } from '../../lib/utils'
import { Badge, EmptyState, Panel, PanelTitle } from '../ui/misc'

function basename(path: string | null): string | null {
  return path ? (path.split(/[\\/]/).pop() ?? null) : null
}

function PdfFrame({ title, src }: { title: string; src: string }) {
  return (
    <figure className="flex flex-col overflow-hidden rounded-xl border border-ink-800 bg-ink-950">
      <figcaption className="flex items-center justify-between border-b border-ink-800 px-3 py-2 text-xs text-ink-400">
        {title}
        <a
          href={src}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 hover:text-ink-100"
        >
          Open <ExternalLink className="size-3" aria-hidden />
        </a>
      </figcaption>
      <iframe
        title={title}
        src={`${src}#view=FitH&toolbar=0`}
        className="h-[70vh] min-h-[28rem] w-full bg-white"
      />
    </figure>
  )
}

function Diff({ report }: { report: TailorReport }) {
  const changed = report.diff.filter((d) => d.chunks.some((c) => c.op !== 'equal'))
  if (changed.length === 0) return <EmptyState title="No changes against the master CV" />
  return (
    <ul className="space-y-3">
      {changed.map((d) => (
        <li key={d.location} className="rounded-xl border border-ink-800 bg-ink-950/30 p-3">
          <div className="mb-1.5 flex items-center gap-2">
            <span className="font-mono text-[11px] text-ink-400">{d.location}</span>
            <span className="ml-auto font-mono text-[11px] text-accent">+{d.words_added}</span>
            <span className="font-mono text-[11px] text-rose-400">−{d.words_removed}</span>
          </div>
          <p className="text-sm leading-relaxed text-ink-300">
            {d.chunks.map((c, i) =>
              c.op === 'equal' ? (
                <span key={i}>{c.text} </span>
              ) : c.op === 'insert' ? (
                <ins key={i} className="rounded bg-accent/15 px-0.5 text-accent no-underline">
                  {c.text}{' '}
                </ins>
              ) : (
                <del key={i} className="rounded bg-rose-500/10 px-0.5 text-rose-300/80">
                  {c.text}{' '}
                </del>
              ),
            )}
          </p>
        </li>
      ))}
    </ul>
  )
}

function FactCheck({ report }: { report: TailorReport }) {
  return (
    <ul className="divide-y divide-ink-800 rounded-xl border border-ink-800">
      {report.fact_check.map((c) => (
        <li key={c.location} className="flex gap-3 px-3 py-2.5">
          {c.ok ? (
            <CircleCheck className="mt-0.5 size-4 shrink-0 text-accent" aria-label="Passed" />
          ) : (
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-rose-400" aria-label="Failed" />
          )}
          <div className="min-w-0">
            <p className="font-mono text-[11px] text-ink-500">{c.location}</p>
            <p className="text-sm text-ink-200">{c.text}</p>
            <p className="mt-0.5 font-mono text-[11px] break-all text-ink-500">
              {c.evidence.join(' · ')}
            </p>
            {c.problems.map((p) => (
              <p key={p} className="mt-0.5 text-xs text-rose-300">
                {p}
              </p>
            ))}
          </div>
        </li>
      ))}
    </ul>
  )
}

export function CvPanel({ job }: { job: Job }) {
  const report = job.tailor_report
  const [view, setView] = useState<'pdf' | 'diff' | 'facts'>('pdf')
  if (!report) {
    return (
      <EmptyState title="No tailored CV yet">
        The CV is tailored after you answer the gap analysis questions.
      </EmptyState>
    )
  }
  const pdf = basename(report.pdf_path)
  const failed = report.fact_check.filter((c) => !c.ok).length
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={report.passed ? 'accent' : 'danger'}>
          {report.passed ? 'All checks passed' : `${report.problems.length} problem(s)`}
        </Badge>
        <Badge tone={report.pages === 1 ? 'neutral' : 'danger'}>
          {report.pages ?? '?'} page{report.pages === 1 ? '' : 's'}
        </Badge>
        <Badge>{report.language.toUpperCase()}</Badge>
        {report.edited ? (
          <Badge tone="info">Edited by you · v{report.edited.version}</Badge>
        ) : (
          <Badge>
            {report.attempts.length} attempt{report.attempts.length === 1 ? '' : 's'}
          </Badge>
        )}
        <Link
          to={`/jobs/${job.id}/cv`}
          className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-accent/40 bg-accent-soft px-2.5 text-xs font-medium text-accent transition-colors hover:bg-accent/20 focus-visible:outline-2 focus-visible:outline-accent"
        >
          <PenLine className="size-3.5" aria-hidden /> Edit CV
        </Link>
        <div
          role="radiogroup"
          aria-label="CV view"
          className="ml-auto flex rounded-lg border border-ink-800 p-0.5"
        >
          {(
            [
              ['pdf', 'Side by side'],
              ['diff', 'Word diff'],
              ['facts', `Fact check${failed ? ` (${failed})` : ''}`],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={view === id}
              onClick={() => setView(id)}
              className={cn(
                'rounded-md px-2.5 py-1 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-accent',
                view === id ? 'bg-ink-800 text-ink-50' : 'text-ink-400 hover:text-ink-100',
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {report.problems.length > 0 && (
        <Panel className="border-rose-500/30 p-4">
          <PanelTitle>Left for you to fix</PanelTitle>
          <ul className="list-disc space-y-1 pl-5 text-sm text-rose-200">
            {report.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </Panel>
      )}

      {view === 'pdf' && (
        <div className="grid gap-4 xl:grid-cols-2">
          <PdfFrame title="Master CV" src={masterPdfUrl(report.language)} />
          {pdf ? (
            <PdfFrame title="Tailored CV" src={fileUrl(job.id, pdf)} />
          ) : (
            <EmptyState title="The tailored CV did not compile" />
          )}
        </div>
      )}
      {view === 'diff' && <Diff report={report} />}
      {view === 'facts' && <FactCheck report={report} />}
    </div>
  )
}
