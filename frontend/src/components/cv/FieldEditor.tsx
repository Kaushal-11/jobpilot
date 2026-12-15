import { CircleAlert, TriangleAlert, Wand2, X } from 'lucide-react'
import type { ReactNode } from 'react'
import type { CvFieldCheck } from '../../lib/types'
import { cn } from '../../lib/utils'

/** One editable CV field with its live rule checks underneath. */
export function FieldEditor({
  fieldKey,
  label,
  value,
  onChange,
  check,
  duplicateVerb = false,
  onRewrite,
  rewriting = false,
  onRemove,
  children,
}: {
  fieldKey: string
  label: string
  value: string
  onChange: (text: string) => void
  check: CvFieldCheck
  duplicateVerb?: boolean
  onRewrite?: () => void
  rewriting?: boolean
  onRemove?: () => void
  children?: ReactNode
}) {
  const errors = check.issues.filter((i) => i.severity === 'error')
  const warnings = check.issues.filter((i) => i.severity === 'warning')
  const rows = Math.max(1, Math.ceil(value.length / 88))
  return (
    <div data-field={fieldKey} className="group/field">
      <div className="flex items-start gap-2">
        <textarea
          aria-label={label}
          value={value}
          rows={rows}
          onChange={(e) => onChange(e.target.value)}
          className={cn(
            'min-h-9 w-full resize-none rounded-lg border bg-ink-950/50 px-3 py-2 text-sm leading-relaxed text-ink-100 transition-colors focus-visible:border-accent/60 focus-visible:ring-2 focus-visible:ring-accent/25 focus-visible:outline-none',
            errors.length ? 'border-rose-500/40' : 'border-ink-800',
          )}
        />
        <div className="flex shrink-0 flex-col gap-1 pt-1">
          {onRewrite && (
            <button
              type="button"
              onClick={onRewrite}
              aria-pressed={rewriting}
              aria-label={`Rewrite ${label}`}
              title="Rewrite this"
              className={cn(
                'grid size-7 place-items-center rounded-md transition-colors focus-visible:outline-2 focus-visible:outline-accent',
                rewriting
                  ? 'bg-accent-soft text-accent'
                  : 'text-ink-500 hover:bg-ink-800 hover:text-accent',
              )}
            >
              <Wand2 className="size-3.5" aria-hidden />
            </button>
          )}
          {onRemove && (
            <button
              type="button"
              onClick={onRemove}
              aria-label={`Remove ${label}`}
              title="Remove this bullet"
              className="grid size-7 place-items-center rounded-md text-ink-600 transition-colors hover:bg-ink-800 hover:text-rose-300 focus-visible:outline-2 focus-visible:outline-accent"
            >
              <X className="size-3.5" aria-hidden />
            </button>
          )}
        </div>
      </div>
      {(check.words !== null || check.issues.length > 0) && (
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 pl-1 text-[11px]">
          {check.words !== null && (
            <span className="font-mono text-ink-500 tabular-nums">{check.words} words</span>
          )}
          {check.verb && (
            <span
              className={cn('font-mono', duplicateVerb ? 'text-rose-300' : 'text-ink-500')}
              title="First word: every bullet needs its own"
            >
              {check.verb}
            </span>
          )}
          {errors.map((i) => (
            <span key={i.rule + i.message} className="inline-flex items-center gap-1 text-rose-300">
              <CircleAlert className="size-3" aria-hidden />
              {i.message}
            </span>
          ))}
          {warnings.map((i) => (
            <span
              key={i.rule + i.message}
              className="inline-flex items-center gap-1 text-amber-300/90"
            >
              <TriangleAlert className="size-3" aria-hidden />
              {i.message}
            </span>
          ))}
        </div>
      )}
      {children}
    </div>
  )
}
