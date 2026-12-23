import { Lock, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { TagInput } from '../filters/TagInput'
import { Button } from '../ui/button'
import { ConfirmDialog } from '../ui/confirm'
import { Badge, Input, Panel } from '../ui/misc'

/** Skill categories and their items. Categories that are skill lines on the CV keep
 *  their names; the user's own categories can be renamed and removed. */
export function SkillsEditor({
  skills,
  cvLabels,
  onChange,
}: {
  skills: Record<string, string[]>
  cvLabels: string[]
  onChange: (next: Record<string, string[]>) => void
}) {
  const [name, setName] = useState('')
  const [removing, setRemoving] = useState<string | null>(null)
  const entries = Object.entries(skills)
  const taken = (label: string, except?: string) =>
    entries.some(([k]) => k !== except && k.trim().toLowerCase() === label.trim().toLowerCase())

  const rename = (from: string, to: string) =>
    onChange(Object.fromEntries(entries.map(([k, v]) => [k === from ? to : k, v])))
  const add = () => {
    const label = name.trim()
    if (!label || taken(label)) return
    onChange({ ...skills, [label]: [] })
    setName('')
  }

  return (
    <Panel className="space-y-5 p-5">
      <p className="text-xs text-ink-500">
        List everything you can honestly claim; each job's CV picks the relevant items and places
        them in your CV's skill lines. Categories marked "CV line" are those lines, so their names
        stay. Add your own categories for anything else.
      </p>
      {entries.map(([label, items], i) => {
        const onCv = cvLabels.includes(label)
        return (
          <div key={i} className="space-y-2">
            {onCv ? (
              <div className="flex items-center gap-2">
                <span className="text-sm font-medium text-ink-100">{label}</span>
                <Badge>
                  <Lock className="size-3" aria-hidden /> CV line
                </Badge>
              </div>
            ) : (
              <div className="flex items-center gap-2">
                <Input
                  aria-label={`Category ${i + 1} name`}
                  className="max-w-sm font-medium"
                  value={label}
                  onChange={(e) => {
                    if (!taken(e.target.value, label)) rename(label, e.target.value)
                  }}
                />
                <Button
                  size="icon"
                  variant="ghost"
                  aria-label={`Remove category ${label || i + 1}`}
                  onClick={() => (items.length ? setRemoving(label) : remove(label))}
                >
                  <Trash2 aria-hidden />
                </Button>
              </div>
            )}
            <TagInput
              label={`${label || 'New category'} items`}
              value={items}
              onChange={(next) => onChange({ ...skills, [label]: next })}
            />
          </div>
        )
      })}
      <form
        className="flex flex-wrap items-center gap-2 border-t border-ink-800 pt-4"
        onSubmit={(e) => {
          e.preventDefault()
          add()
        }}
      >
        <Input
          aria-label="New category name"
          placeholder="New category, e.g. Speech & Audio"
          className="max-w-sm"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button type="submit" size="sm" disabled={!name.trim() || taken(name)}>
          <Plus aria-hidden /> Add category
        </Button>
        {name.trim() && taken(name) && (
          <span className="text-xs text-cue-300">That category exists already.</span>
        )}
      </form>
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(open) => !open && setRemoving(null)}
        title={`Remove ${removing ?? ''}?`}
        description="The category and its skills are removed when you save."
        confirmLabel="Remove"
        danger
        onConfirm={() => {
          if (removing !== null) remove(removing)
          setRemoving(null)
        }}
      />
    </Panel>
  )

  function remove(label: string) {
    onChange(Object.fromEntries(entries.filter(([k]) => k !== label)))
  }
}
