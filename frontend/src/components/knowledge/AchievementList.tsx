import { Plus, X } from 'lucide-react'
import type { FactAchievement } from '../../lib/types'
import { Button } from '../ui/button'
import { EmptyState, Input, Panel, Textarea } from '../ui/misc'

/** Certifications, hackathons or publications: name, date, detail and a public link. */
export function AchievementList({
  noun,
  hint,
  items,
  withDoi = false,
  onChange,
}: {
  noun: string
  hint: string
  items: FactAchievement[]
  withDoi?: boolean
  onChange: (next: FactAchievement[]) => void
}) {
  const set = (i: number, patch: Partial<FactAchievement>) =>
    onChange(items.map((a, j) => (j === i ? { ...a, ...patch } : a)))
  return (
    <div className="space-y-4">
      <p className="text-xs text-ink-500">{hint}</p>
      {items.length === 0 && <EmptyState title={`No ${noun}s yet`} />}
      {items.map((item, i) => (
        <Panel key={i} className="space-y-2 p-4">
          <div className="flex items-center gap-2">
            <Input
              aria-label={`${noun} ${i + 1} name`}
              placeholder="Name"
              className="font-medium"
              value={item.name}
              onChange={(e) => set(i, { name: e.target.value })}
            />
            <Input
              aria-label={`${noun} ${i + 1} date`}
              placeholder="Date, e.g. 10/2024"
              className="w-40 shrink-0"
              value={item.date}
              onChange={(e) => set(i, { date: e.target.value })}
            />
            <Button
              size="icon"
              variant="ghost"
              aria-label={`Remove ${noun} ${i + 1}`}
              onClick={() => onChange(items.filter((_, j) => j !== i))}
            >
              <X aria-hidden />
            </Button>
          </div>
          <Textarea
            aria-label={`${noun} ${i + 1} detail`}
            placeholder="What it was: issuer, result, topic"
            rows={2}
            value={item.detail}
            onChange={(e) => set(i, { detail: e.target.value })}
          />
          <div className="grid gap-2 sm:grid-cols-2">
            <Input
              aria-label={`${noun} ${i + 1} link`}
              placeholder="https:// link (certificate, paper, project page)"
              value={item.url ?? ''}
              onChange={(e) => set(i, { url: e.target.value })}
            />
            {withDoi && (
              <Input
                aria-label={`${noun} ${i + 1} DOI`}
                placeholder="DOI"
                value={item.doi ?? ''}
                onChange={(e) => set(i, { doi: e.target.value })}
              />
            )}
          </div>
        </Panel>
      ))}
      <Button size="sm" onClick={() => onChange([...items, { name: '', date: '', detail: '' }])}>
        <Plus aria-hidden /> Add {noun}
      </Button>
    </div>
  )
}
