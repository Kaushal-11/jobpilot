/** Helpers for the Knowledge page: ids for new entries and a clean copy before saving. */

import type { FactMetric, FactProject, Facts } from './types'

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

/** A new project with its own description file in cv/projects/. */
export function newProject(name: string, facts: Facts): FactProject {
  const id = uniqueId(
    slugify(name),
    facts.projects.map((p) => p.id),
  )
  return { id, name: name.trim(), source_file: `${id}.md`, tools: [], metrics: [], claims: [] }
}

const blankMetric = (m: FactMetric) => !m.value.trim() && !m.context.trim()

/** The facts as the server should get them: blank rows dropped, empty text left out. */
export function cleanFacts(facts: Facts): Facts {
  const entry = <T extends { metrics?: FactMetric[]; claims?: string[]; details?: string | null }>(
    e: T,
  ): T => ({
    ...e,
    metrics: (e.metrics ?? [])
      .filter((m) => !blankMetric(m))
      .map((m) => ({ ...m, unit: m.unit?.trim() ? m.unit.trim() : null })),
    claims: (e.claims ?? []).map((c) => c.trim()).filter(Boolean),
    details: e.details?.trim() ? e.details.trim() : null,
  })
  return {
    ...facts,
    experience: facts.experience.map(entry),
    projects: facts.projects.map(entry),
    notes: (facts.notes ?? []).filter((n) => n.title.trim() || n.text.trim()),
  }
}
