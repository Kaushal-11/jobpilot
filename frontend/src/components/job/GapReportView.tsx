import { TriangleAlert } from 'lucide-react'
import type { GapReport, SkillStatus } from '../../lib/types'
import { cn } from '../../lib/utils'
import { ScoreRing } from '../ScoreRing'
import { Badge } from '../ui/misc'

const TONE: Record<SkillStatus, 'accent' | 'warn' | 'danger'> = {
  matched: 'accent',
  partial: 'warn',
  missing: 'danger',
}

export function GapReportView({ report }: { report: GapReport }) {
  const order: SkillStatus[] = ['missing', 'partial', 'matched']
  const skills = [...report.skills].sort(
    (a, b) =>
      Number(a.kind === 'preferred') - Number(b.kind === 'preferred') ||
      order.indexOf(a.status) - order.indexOf(b.status),
  )
  return (
    <div className="space-y-5">
      <div className="flex items-start gap-4">
        <ScoreRing score={report.match_score} size={56} />
        <div className="min-w-0">
          <p className="text-sm leading-relaxed text-ink-200">{report.summary}</p>
          {report.cvrole && (
            <p className="mt-1 text-xs text-ink-400">
              CV role line: <span className="text-ink-200">{report.cvrole}</span>
            </p>
          )}
          <ProjectPicks report={report} />
        </div>
      </div>

      {report.warnings.length > 0 && (
        <ul className="space-y-1.5">
          {report.warnings.map((w) => (
            <li key={w} className="flex gap-2 text-xs text-amber-200">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden /> {w}
            </li>
          ))}
        </ul>
      )}

      <ul className="divide-y divide-ink-800 rounded-xl border border-ink-800">
        {skills.map((s) => (
          <li
            key={`${s.kind}-${s.skill}`}
            className="flex flex-wrap items-start gap-x-3 gap-y-1 px-3 py-2.5"
          >
            <Badge tone={TONE[s.status]} className="mt-0.5 w-16 justify-center">
              {s.status}
            </Badge>
            <div className="min-w-0 flex-1">
              <p className="text-sm text-ink-100">
                {s.skill}
                <span
                  className={cn(
                    'ml-2 text-[11px]',
                    s.kind === 'required' ? 'text-ink-400' : 'text-ink-500',
                  )}
                >
                  {s.kind}
                </span>
              </p>
              {s.note && <p className="mt-0.5 text-xs text-ink-400">{s.note}</p>}
              {s.evidence.length > 0 && (
                <p className="mt-1 font-mono text-[11px] break-all text-ink-500">
                  {s.evidence.join(' · ')}
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>

      {report.suggested_edits.length > 0 && (
        <div>
          <h3 className="mb-2 text-xs font-medium text-ink-300">Suggested edits</h3>
          <ul className="space-y-2">
            {report.suggested_edits.map((e, i) => (
              <li
                key={i}
                className="rounded-lg border border-ink-800 bg-ink-950/30 px-3 py-2 text-sm"
              >
                <span className="font-mono text-[11px] text-ink-500">{e.target}</span>
                <p className="text-ink-200">{e.change}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

/** The projects picked for the CV's slots, best match first. */
function ProjectPicks({ report }: { report: GapReport }) {
  if (!report.projects) {
    // Reports from before project slots chose only slot 1.
    if (!report.slot1) return null
    return (
      <p className="mt-1 text-xs text-ink-400">
        Project slot 1: <span className="text-ink-200">{report.slot1.project_id ?? 'removed'}</span>{' '}
        · {report.slot1.reason}
      </p>
    )
  }
  if (report.projects.length === 0) {
    return (
      <p className="mt-1 text-xs text-ink-400">
        Projects: none fit this job, so the CV leaves them out.
      </p>
    )
  }
  return (
    <ol className="mt-1 space-y-0.5 text-xs text-ink-400">
      {report.projects.map((p, i) => (
        <li key={p.project_id}>
          Slot {i + 1}: <span className="text-ink-200">{p.project_id}</span> · {p.reason}
        </li>
      ))}
    </ol>
  )
}
