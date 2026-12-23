import { Sparkles } from 'lucide-react'
import { useState } from 'react'
import { mergeTools } from '../../lib/knowledge'
import type { OrganizeKind } from '../../lib/types'
import { TagInput } from '../filters/TagInput'
import { Button } from '../ui/button'
import { Textarea } from '../ui/misc'
import { OrganizeDialog } from './OrganizeDialog'

export interface EntryValue {
  tools: string[]
  description?: string | null
}

/** Tools and the free-text description of one experience or project. */
export function EntryFields<T extends EntryValue>({
  label,
  kind,
  value,
  onChange,
}: {
  label: string
  kind: OrganizeKind
  value: T
  onChange: (next: T) => void
}) {
  const [organizing, setOrganizing] = useState(false)
  const description = value.description ?? ''
  return (
    <div className="space-y-5">
      <TagInput
        label="Tools"
        hint="Every tool, library, model or method you used here."
        value={value.tools}
        onChange={(tools) => onChange({ ...value, tools })}
      />
      <DescriptionField
        label={label}
        value={description}
        onChange={(text) => onChange({ ...value, description: text })}
        onOrganize={() => setOrganizing(true)}
      />
      <OrganizeDialog
        open={organizing}
        onOpenChange={setOrganizing}
        text={description}
        kind={kind}
        title={label}
        tools={value.tools}
        onApply={(text, tools) =>
          onChange({ ...value, description: text, tools: mergeTools(value.tools, tools) })
        }
      />
    </div>
  )
}

/** A description box with its "Organize with Claude" button. */
export function DescriptionField({
  label,
  value,
  onChange,
  onOrganize,
  heading = 'Description',
}: {
  label: string
  value: string
  onChange: (text: string) => void
  onOrganize: () => void
  heading?: string
}) {
  return (
    <div>
      <div className="flex flex-wrap items-end gap-2">
        <div>
          <span className="text-sm font-medium text-ink-100">{heading}</span>
          <span className="mt-0.5 block text-xs text-ink-500">
            One point per line or whole paragraphs, in your own words. Numbers and tools written
            here count as facts; a sentence does not need a number.
          </span>
        </div>
        <Button
          size="sm"
          variant="ghost"
          className="ml-auto"
          disabled={!value.trim()}
          onClick={onOrganize}
        >
          <Sparkles aria-hidden /> Organize with Claude
        </Button>
      </div>
      <Textarea
        aria-label={`${label} ${heading.toLowerCase()}`}
        className="mt-2"
        rows={Math.min(14, Math.max(5, value.split('\n').length + 1))}
        placeholder={'- Built ... with ... for ...\n- Reached ... on ...'}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  )
}
