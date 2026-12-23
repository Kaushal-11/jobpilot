/** Helpers for the Knowledge page: ids for new entries and a clean copy before saving. */

import type { FactAchievement, FactProject, Facts } from './types'

/** 'Voice Search (v2)' -> 'voice-search-v2'. */
export function slugify(text: string): string {
  return (
    text
      .toLowerCase()
      .normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '') || 'item'
  )
}

/** `base`, or `base-2`, `base-3`... whichever is not taken yet. */
export function uniqueId(base: string, taken: Iterable<string>): string {
  const used = new Set(taken)
  if (!used.has(base)) return base
  let n = 2
  while (used.has(`${base}-${n}`)) n += 1
  return `${base}-${n}`
}

export function newProject(name: string, facts: Facts): FactProject {
  const id = uniqueId(
    slugify(name),
    facts.projects.map((p) => p.id),
  )
  return { id, name: name.trim(), tools: [], description: '' }
}

/** Organized points as description text, one '- point' per line. */
export function pointsToText(points: string[]): string {
  return points.map((p) => `- ${p.replace(/^[-*•]\s*/, '').trim()}`).join('\n')
}

/** `current` plus the tools from `extra` it does not have yet (case-insensitive). */
export function mergeTools(current: string[], extra: string[]): string[] {
  const seen = new Set(current.map((t) => t.toLowerCase()))
  const out = [...current]
  for (const tool of extra) {
    if (!seen.has(tool.toLowerCase())) {
      seen.add(tool.toLowerCase())
      out.push(tool)
    }
  }
  return out
}

const text = (value: string | null | undefined): string | null =>
  value?.trim() ? value.trim() : null

const cleanPairs = (pairs: Record<string, string> | undefined): Record<string, string> =>
  Object.fromEntries(
    Object.entries(pairs ?? {})
      .map(([k, v]) => [k.trim(), v.trim()])
      .filter(([k, v]) => k && v),
  )

const cleanAchievements = (items: FactAchievement[] | undefined): FactAchievement[] =>
  (items ?? [])
    .filter((a) => a.name.trim() || a.detail.trim())
    .map((a) => ({
      ...a,
      name: a.name.trim(),
      date: a.date.trim(),
      detail: a.detail.trim(),
      url: text(a.url),
      doi: text(a.doi),
    }))

/** The facts as the server should get them: blank rows dropped, empty text left out. */
export function cleanFacts(facts: Facts): Facts {
  const entry = <T extends { description?: string | null }>(e: T): T => ({
    ...e,
    description: text(e.description),
  })
  return {
    ...facts,
    person: {
      ...facts.person,
      languages: cleanPairs(facts.person.languages),
      links: cleanPairs(facts.person.links),
    },
    education: facts.education
      .filter((e) => e.institution.trim() || e.degree.trim())
      .map((e) => ({ ...e, grade: text(e.grade) })),
    skills: Object.fromEntries(
      Object.entries(facts.skills)
        .map(([k, v]) => [k.trim(), v] as const)
        .filter(([k]) => k),
    ),
    experience: facts.experience.map(entry),
    projects: facts.projects.map(entry),
    certifications: cleanAchievements(facts.certifications),
    publications: cleanAchievements(facts.publications),
    hackathons: cleanAchievements(facts.hackathons),
    notes: (facts.notes ?? []).filter((n) => n.title.trim() || n.text.trim()),
  }
}

/** What would stop a save, in words (the server checks again). */
export function draftProblems(facts: Facts): string[] {
  const problems: string[] = []
  if (!facts.person.name.trim()) problems.push('Your name is empty.')
  if (Object.keys(facts.skills).some((k) => !k.trim()))
    problems.push('A skill category has no name.')
  if (facts.projects.some((p) => !p.name.trim())) problems.push('A project has no name.')
  return problems
}
