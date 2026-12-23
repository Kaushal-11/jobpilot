import { Plus, X } from 'lucide-react'
import type { FactMetric } from '../../lib/types'
import { TagInput } from '../filters/TagInput'
import { Button } from '../ui/button'
import { Input, Textarea } from '../ui/misc'

export interface EntryValue {
  tools: string[]
  metrics?: FactMetric[]
  claims?: string[]
  details?: string | null
}

/** Tools, metrics, claims and free-text details of one experience or project. */
export function EntryFields<T extends EntryValue>({
  label,
  value,
  onChange,
}: {
  label: string
  value: T
  onChange: (next: T) => void
}) {
  const metrics = value.metrics ?? []
  const claims = value.claims ?? []
  const setMetric = (i: number, patch: Partial<FactMetric>) =>
    onChange({ ...value, metrics: metrics.map((m, j) => (j === i ? { ...m, ...patch } : m)) })

  return (
    <div className="space-y-5">
      <TagInput
        label="Tools"
        hint="Every tool, library, model or method you used here."
        value={value.tools}
        onChange={(tools) => onChange({ ...value, tools })}
      />

      <fieldset>
        <legend className="text-sm font-medium text-ink-100">Metrics</legend>
        <p className="mt-0.5 text-xs text-ink-500">
          Numbers as you would write them (97%, 100+, 0.23) and what they measure.
        </p>
        <div className="mt-2 space-y-2">
          {metrics.map((m, i) => (
            <div key={i} className="grid grid-cols-[6rem_6rem_minmax(0,1fr)_auto] gap-2">
              <Input
                aria-label={`${label} metric ${i + 1} value`}
                placeholder="Value"
                value={m.value}
                onChange={(e) => setMetric(i, { value: e.target.value })}
              />
              <Input
                aria-label={`${label} metric ${i + 1} unit`}
                placeholder="Unit"
                value={m.unit ?? ''}
                onChange={(e) => setMetric(i, { unit: e.target.value })}
              />
              <Input
                aria-label={`${label} metric ${i + 1} context`}
                placeholder="What it measures"
                value={m.context}
                onChange={(e) => setMetric(i, { context: e.target.value })}
              />
              <Button
                size="icon"
                variant="ghost"
                aria-label={`Remove ${label} metric ${i + 1}`}
                onClick={() => onChange({ ...value, metrics: metrics.filter((_, j) => j !== i) })}
              >
                <X aria-hidden />
              </Button>
            </div>
          ))}
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              onChange({ ...value, metrics: [...metrics, { value: '', unit: '', context: '' }] })
            }
          >
            <Plus aria-hidden /> Add metric
          </Button>
        </div>
      </fieldset>

      <fieldset>
        <legend className="text-sm font-medium text-ink-100">Claims</legend>
        <p className="mt-0.5 text-xs text-ink-500">One thing you did or built per line.</p>
        <div className="mt-2 space-y-2">
          {claims.map((c, i) => (
            <div key={i} className="flex gap-2">
              <Textarea
                aria-label={`${label} claim ${i + 1}`}
                rows={2}
                value={c}
                onChange={(e) =>
                  onChange({
                    ...value,
                    claims: claims.map((x, j) => (j === i ? e.target.value : x)),
                  })
                }
              />
              <Button
                size="icon"
                variant="ghost"
                aria-label={`Remove ${label} claim ${i + 1}`}
                onClick={() => onChange({ ...value, claims: claims.filter((_, j) => j !== i) })}
              >
                <X aria-hidden />
              </Button>
            </div>
          ))}
          <Button
            size="sm"
            variant="ghost"
            onClick={() => onChange({ ...value, claims: [...claims, ''] })}
          >
            <Plus aria-hidden /> Add claim
          </Button>
        </div>
      </fieldset>

      <label className="block">
        <span className="text-sm font-medium text-ink-100">Details</span>
        <span className="mt-0.5 block text-xs text-ink-500">
          Anything else, in your own words. Numbers and tools written here count as facts the agent
          may use.
        </span>
        <Textarea
          aria-label={`${label} details`}
          className="mt-2"
          rows={4}
          value={value.details ?? ''}
          onChange={(e) => onChange({ ...value, details: e.target.value })}
        />
      </label>
    </div>
  )
}
