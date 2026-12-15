import { X } from 'lucide-react'
import { useId, useState } from 'react'
import { addTerms } from '../../lib/filters'
import { cn } from '../../lib/utils'

/** A list of terms as removable chips. Enter or comma adds; pasting a list adds them all;
 *  Backspace in the empty box removes the last one. */
export function TagInput({
  label,
  hint,
  value,
  onChange,
  placeholder = 'Type and press Enter',
  tone = 'neutral',
}: {
  label: string
  hint?: string
  value: string[]
  onChange: (next: string[]) => void
  placeholder?: string
  tone?: 'neutral' | 'accent' | 'danger'
}) {
  const [text, setText] = useState('')
  const id = useId()
  const commit = (raw: string) => {
    if (raw.trim()) onChange(addTerms(value, raw))
    setText('')
  }
  const chip = {
    neutral: 'border-ink-700 bg-ink-850 text-ink-200',
    accent: 'border-accent/30 bg-accent-soft text-accent',
    danger: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
  }[tone]

  return (
    <div>
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-sm font-medium text-ink-100">
          {label}
        </label>
        <span className="font-mono text-[10px] text-ink-500 tabular-nums">{value.length}</span>
      </div>
      {hint && <p className="mt-0.5 text-xs text-ink-500">{hint}</p>}
      <div
        className="mt-2 flex min-h-10 flex-wrap items-center gap-1.5 rounded-lg border border-ink-700 bg-ink-950/60 p-1.5 transition-colors focus-within:border-accent/60 focus-within:ring-2 focus-within:ring-accent/25"
        data-tags={label}
      >
        {value.map((term) => (
          <span
            key={term}
            className={cn(
              'inline-flex items-center gap-1 rounded-md border py-0.5 pr-1 pl-2 text-xs',
              chip,
            )}
          >
            {term}
            <button
              type="button"
              onClick={() => onChange(value.filter((t) => t !== term))}
              aria-label={`Remove ${term} from ${label}`}
              className="grid size-4 place-items-center rounded opacity-60 hover:bg-ink-700/50 hover:opacity-100 focus-visible:outline-2 focus-visible:outline-accent"
            >
              <X className="size-3" aria-hidden />
            </button>
          </span>
        ))}
        <input
          id={id}
          value={text}
          onChange={(e) => {
            const v = e.target.value
            if (v.includes(',')) commit(v)
            else setText(v)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              commit(text)
            } else if (e.key === 'Backspace' && !text && value.length) {
              onChange(value.slice(0, -1))
            }
          }}
          onPaste={(e) => {
            const pasted = e.clipboardData.getData('text')
            if (/[\n,]/.test(pasted)) {
              e.preventDefault()
              commit(text + pasted)
            }
          }}
          onBlur={() => commit(text)}
          placeholder={value.length ? 'Add more' : placeholder}
          className="h-7 min-w-32 flex-1 bg-transparent px-1.5 text-sm text-ink-100 placeholder:text-ink-500 focus:outline-none"
        />
      </div>
    </div>
  )
}
