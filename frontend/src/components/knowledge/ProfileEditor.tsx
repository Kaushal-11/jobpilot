import { Plus, X } from 'lucide-react'
import { useState } from 'react'
import type { FactEducation, FactPerson } from '../../lib/types'
import { Button } from '../ui/button'
import { Input, Panel } from '../ui/misc'

/** Personal details and education. They are printed on the CV as they are and never
 *  rewritten per job, but cover letters and emails may use them. */
export function ProfileEditor({
  person,
  education,
  onPerson,
  onEducation,
}: {
  person: FactPerson
  education: FactEducation[]
  onPerson: (next: FactPerson) => void
  onEducation: (next: FactEducation[]) => void
}) {
  const setEdu = (i: number, patch: Partial<FactEducation>) =>
    onEducation(education.map((e, j) => (j === i ? { ...e, ...patch } : e)))
  return (
    <div className="space-y-4">
      <Panel className="space-y-4 p-5">
        <p className="text-xs text-ink-500">
          Printed on your CV as they are; tailoring never changes them.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name">
            <Input
              aria-label="Name"
              value={person.name}
              onChange={(e) => onPerson({ ...person, name: e.target.value })}
            />
          </Field>
          <Field label="Location">
            <Input
              aria-label="Location"
              value={person.location}
              onChange={(e) => onPerson({ ...person, location: e.target.value })}
            />
          </Field>
        </div>
        <Pairs
          title="Languages"
          keyLabel="Language"
          valueLabel="Level, e.g. Fluent or B1"
          value={person.languages}
          onChange={(languages) => onPerson({ ...person, languages })}
        />
        <Pairs
          title="Links"
          keyLabel="Name, e.g. github"
          valueLabel="https://..."
          value={person.links ?? {}}
          onChange={(links) => onPerson({ ...person, links })}
        />
      </Panel>

      <Panel className="space-y-3 p-5">
        <h2 className="text-sm font-medium text-ink-100">Education</h2>
        {education.map((edu, i) => (
          <div key={i} className="grid gap-2 sm:grid-cols-[2fr_2fr_1fr_1fr_auto]">
            <Input
              aria-label={`Education ${i + 1} institution`}
              placeholder="Institution"
              value={edu.institution}
              onChange={(e) => setEdu(i, { institution: e.target.value })}
            />
            <Input
              aria-label={`Education ${i + 1} degree`}
              placeholder="Degree"
              value={edu.degree}
              onChange={(e) => setEdu(i, { degree: e.target.value })}
            />
            <Input
              aria-label={`Education ${i + 1} dates`}
              placeholder="Dates"
              value={edu.dates}
              onChange={(e) => setEdu(i, { dates: e.target.value })}
            />
            <Input
              aria-label={`Education ${i + 1} grade`}
              placeholder="Grade"
              value={edu.grade ?? ''}
              onChange={(e) => setEdu(i, { grade: e.target.value })}
            />
            <Button
              size="icon"
              variant="ghost"
              aria-label={`Remove education ${i + 1}`}
              onClick={() => onEducation(education.filter((_, j) => j !== i))}
            >
              <X aria-hidden />
            </Button>
          </div>
        ))}
        <Button
          size="sm"
          variant="ghost"
          onClick={() => onEducation([...education, { institution: '', degree: '', dates: '' }])}
        >
          <Plus aria-hidden /> Add education
        </Button>
      </Panel>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <span className="text-xs text-ink-400">{label}</span>
      {children}
    </div>
  )
}

/** Name/value rows (languages, links), kept as rows while typing so a half-typed name
 *  never merges with another one. */
function Pairs({
  title,
  keyLabel,
  valueLabel,
  value,
  onChange,
}: {
  title: string
  keyLabel: string
  valueLabel: string
  value: Record<string, string>
  onChange: (next: Record<string, string>) => void
}) {
  const [rows, setRows] = useState<[string, string][]>(() => Object.entries(value))
  const update = (next: [string, string][]) => {
    setRows(next)
    onChange(Object.fromEntries(next.filter(([k]) => k.trim())))
  }
  return (
    <div className="space-y-2">
      <h2 className="text-sm font-medium text-ink-100">{title}</h2>
      {rows.map(([k, v], i) => (
        <div key={i} className="grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto] gap-2">
          <Input
            aria-label={`${title} ${i + 1} name`}
            placeholder={keyLabel}
            value={k}
            onChange={(e) => update(rows.map((r, j) => (j === i ? [e.target.value, r[1]] : r)))}
          />
          <Input
            aria-label={`${title} ${i + 1} value`}
            placeholder={valueLabel}
            value={v}
            onChange={(e) => update(rows.map((r, j) => (j === i ? [r[0], e.target.value] : r)))}
          />
          <Button
            size="icon"
            variant="ghost"
            aria-label={`Remove ${title.toLowerCase()} ${i + 1}`}
            onClick={() => update(rows.filter((_, j) => j !== i))}
          >
            <X aria-hidden />
          </Button>
        </div>
      ))}
      <Button size="sm" variant="ghost" onClick={() => update([...rows, ['', '']])}>
        <Plus aria-hidden /> Add {title === 'Links' ? 'link' : 'language'}
      </Button>
    </div>
  )
}
