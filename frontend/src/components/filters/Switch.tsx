import type { ReactNode } from 'react'
import { cn } from '../../lib/utils'

/** An on/off switch with its label and an optional line of explanation. */
export function Switch({
  checked,
  onChange,
  label,
  hint,
}: {
  checked: boolean
  onChange: (value: boolean) => void
  label: ReactNode
  hint?: ReactNode
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={cn(
          'relative mt-0.5 h-5 w-9 shrink-0 rounded-full border transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
          checked ? 'border-accent bg-accent' : 'border-ink-700 bg-ink-800',
        )}
      >
        <span
          aria-hidden
          className={cn(
            'absolute top-0.5 left-0 size-3.5 rounded-full bg-ink-50 shadow transition-transform',
            checked ? 'translate-x-[1.125rem] bg-ink-950' : 'translate-x-0.5',
          )}
        />
      </button>
      <span>
        <span className="block text-sm text-ink-100">{label}</span>
        {hint && <span className="mt-0.5 block text-xs text-ink-500">{hint}</span>}
      </span>
    </label>
  )
}
