/** Mark the JD's skills in its text, coloured by the gap analysis verdict. */

import type { SkillStatus, SkillVerdict } from './types'

export interface Segment {
  text: string
  status?: SkillStatus
  skill?: string
}

const STOP = new Set(
  'and or the with for of in on to a an at by as is are be or years year experience experienced strong good very knowledge skills skill using use plus nice have has related field degree similar'.split(
    ' ',
  ),
)

const escape = (s: string): string => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** Terms to look for: the whole phrase first, then its distinctive words. */
export function termsFor(skill: string): string[] {
  const phrase = skill.trim()
  const words = phrase
    .split(/[\s,/()]+/)
    .map((w) => w.replace(/^[^\w+#]+|[^\w+#]+$/g, ''))
    .filter((w) => w.length >= 2 && !STOP.has(w.toLowerCase()) && !/^\d+\+?$/.test(w))
  return [phrase, ...words.filter((w) => w.length >= 3 || /[A-Z]/.test(w))]
}

interface Hit {
  start: number
  end: number
  status: SkillStatus
  skill: string
}

export function highlightJd(text: string, skills: SkillVerdict[]): Segment[] {
  const hits: Hit[] = []
  const taken = (start: number, end: number) => hits.some((h) => start < h.end && end > h.start)
  for (const verdict of skills) {
    for (const term of termsFor(verdict.skill)) {
      const pattern = new RegExp(`(?<![\\w])${escape(term)}(?![\\w])`, 'gi')
      let found = false
      for (const match of text.matchAll(pattern)) {
        const start = match.index
        const end = start + match[0].length
        if (!taken(start, end)) {
          hits.push({ start, end, status: verdict.status, skill: verdict.skill })
          found = true
        }
      }
      if (found) break // the whole phrase matched: skip its single words
    }
  }
  hits.sort((a, b) => a.start - b.start)
  const segments: Segment[] = []
  let at = 0
  for (const hit of hits) {
    if (hit.start > at) segments.push({ text: text.slice(at, hit.start) })
    segments.push({ text: text.slice(hit.start, hit.end), status: hit.status, skill: hit.skill })
    at = hit.end
  }
  if (at < text.length) segments.push({ text: text.slice(at) })
  return segments
}
