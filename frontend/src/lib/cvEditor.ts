/** CV editor helpers. Field keys match the backend (app/cveditor/fields.py):
 *  role, project.0.name, project.0.tech, project.0.bullet.1, experience.2.tech,
 *  experience.2.bullet.0, skill.3. */

import type { CvCheckReport, CvContent, CvFieldCheck, DiffChunk } from './types'

export const cvKey = (jobId: number) => ['cv', jobId] as const
export const chatKey = (jobId: number) => ['cv', jobId, 'chat'] as const

/** Locked projects (from the user's profile) keep their slot and name. The server
 *  sets `kind` to the project's name for them, else 'JD-specific' or 'placeholder'. */
export function isLockedProject(kind: string): boolean {
  return kind !== 'JD-specific' && kind !== 'placeholder'
}

export const CV_SOURCE_LABEL = {
  agent: 'Agent',
  manual: 'Your edit',
  rewrite: 'Rewrite',
  chat: 'Chat',
  restore: 'Restored',
} as const

/** Every editable field as [key, text], in CV order (removed projects skipped). */
export function fieldTexts(content: CvContent): [string, string][] {
  const out: [string, string][] = [['role', content.role]]
  content.projects.forEach((p, i) => {
    if (p.removed) return
    if (!isLockedProject(p.kind)) out.push([`project.${i}.name`, p.name])
    out.push([`project.${i}.tech`, p.tech])
    p.bullets.forEach((b, j) => out.push([`project.${i}.bullet.${j}`, b]))
  })
  content.experiences.forEach((e, i) => {
    out.push([`experience.${i}.tech`, e.tech])
    e.bullets.forEach((b, j) => out.push([`experience.${i}.bullet.${j}`, b]))
  })
  content.skills.forEach((s, i) => {
    if (!s.locked) out.push([`skill.${i}`, s.items])
  })
  return out
}

export function getField(content: CvContent, key: string): string | undefined {
  return fieldTexts(content).find(([k]) => k === key)?.[1]
}

/** A copy of the content with one field replaced. Unknown or locked keys change nothing. */
export function setField(content: CvContent, key: string, text: string): CvContent {
  if (getField(content, key) === undefined) return content
  const next: CvContent = structuredClone(content)
  const [kind, a, part, b] = key.split('.')
  if (kind === 'role') next.role = text
  else if (kind === 'skill') next.skills[Number(a)].items = text
  else {
    const owner = kind === 'project' ? next.projects[Number(a)] : next.experiences[Number(a)]
    if (part === 'bullet') owner.bullets[Number(b)] = text
    else if (part === 'tech') owner.tech = text
    else if ('name' in owner) owner.name = text
  }
  return next
}

/** "MediBot, bullet 2", "Research Intern, Speech Lab, tech line", "Skills: Concepts". */
export function fieldLabel(content: CvContent, key: string): string {
  const [kind, a, part, b] = key.split('.')
  if (kind === 'role') return 'Role line'
  const index = Number(a)
  if (kind === 'skill') return `Skills: ${content.skills[index]?.label ?? index + 1}`
  let owner: string
  if (kind === 'project') {
    const p = content.projects[index]
    owner =
      p?.kind === 'JD-specific' || p?.kind === 'placeholder'
        ? `Slot 1 (${p.name.slice(0, 40)})`
        : (p?.name.split(/[ :]/)[0] ?? `Project ${index + 1}`)
  } else {
    const e = content.experiences[index]
    owner = e ? `${e.role}, ${e.org}` : `Experience ${index + 1}`
  }
  if (part === 'bullet') return `${owner}, bullet ${Number(b) + 1}`
  return `${owner}, ${part === 'name' ? 'name' : 'tech line'}`
}

export function sameContent(a: CvContent, b: CvContent): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}

export const EMPTY_CHECK: CvFieldCheck = { words: null, verb: null, issues: [] }

export function checkFor(report: CvCheckReport | undefined, key: string): CvFieldCheck {
  return report?.fields[key] ?? EMPTY_CHECK
}

/** The text as printed: highlight markers removed. */
export function plainText(text: string): string {
  return text
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/\s+/g, ' ')
    .trim()
}

/** Word diff (longest common subsequence), merged into runs, for proposed edits. */
export function wordDiff(before: string, after: string): DiffChunk[] {
  const a = before.split(/\s+/).filter(Boolean)
  const b = after.split(/\s+/).filter(Boolean)
  const table: number[][] = Array.from({ length: a.length + 1 }, () =>
    new Array<number>(b.length + 1).fill(0),
  )
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i][j] =
        a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1])
    }
  }
  const chunks: DiffChunk[] = []
  const push = (op: DiffChunk['op'], word: string) => {
    const last = chunks[chunks.length - 1]
    if (last && last.op === op) last.text += ` ${word}`
    else chunks.push({ op, text: word })
  }
  let i = 0
  let j = 0
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      push('equal', a[i])
      i++
      j++
    } else if (table[i + 1][j] >= table[i][j + 1]) {
      push('delete', a[i++])
    } else {
      push('insert', b[j++])
    }
  }
  while (i < a.length) push('delete', a[i++])
  while (j < b.length) push('insert', b[j++])
  return chunks
}

/** Quick instructions for "rewrite this". */
export const QUICK_REWRITES = [
  'Shorter',
  'Stronger opening verb',
  'Closer to the job description',
  'Bring the metric forward',
] as const
