import { useMemo } from 'react'
import { highlightJd } from '../../lib/highlight'
import type { SkillStatus, SkillVerdict } from '../../lib/types'
import { cn } from '../../lib/utils'

const MARK: Record<SkillStatus, string> = {
  matched: 'bg-accent/15 text-accent decoration-accent/50',
  partial: 'bg-amber-400/10 text-amber-200 decoration-amber-300/50',
  missing: 'bg-rose-500/10 text-rose-200 decoration-rose-400/60 decoration-wavy',
}

export function Legend() {
  return (
    <div className="flex flex-wrap gap-3 text-[11px] text-ink-400">
      {(['matched', 'partial', 'missing'] as const).map((s) => (
        <span key={s} className="inline-flex items-center gap-1.5">
          <span aria-hidden className={cn('size-2 rounded-sm', MARK[s].split(' ')[0])} />
          {s}
        </span>
      ))}
    </div>
  )
}

export function JdView({ text, skills }: { text: string; skills: SkillVerdict[] }) {
  const segments = useMemo(() => highlightJd(text, skills), [text, skills])
  return (
    <div className="max-h-[38rem] overflow-y-auto pr-2 text-sm leading-relaxed whitespace-pre-wrap text-ink-300">
      {segments.map((seg, i) =>
        seg.status ? (
          <mark
            key={i}
            title={`${seg.skill}: ${seg.status}`}
            className={cn('rounded px-0.5 underline underline-offset-4', MARK[seg.status])}
          >
            {seg.text}
          </mark>
        ) : (
          <span key={i}>{seg.text}</span>
        ),
      )}
    </div>
  )
}
