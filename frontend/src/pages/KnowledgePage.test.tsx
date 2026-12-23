import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { cleanFacts, newProject, slugify, uniqueId } from '../lib/knowledge'
import type { Facts, FactsState } from '../lib/types'
import { baseApi, renderRoute } from '../test/harness'

const FACTS: Facts = {
  confirmed: true,
  updated: '2026-12-20',
  person: { name: 'Alex Example' },
  skills: { 'Programming Languages': ['Python'], Concepts: ['NLP'] },
  experience: [
    {
      id: 'speech-lab',
      role: 'Research Intern',
      org: 'Example Speech Lab',
      dates: '02/2026 -- 06/2026',
      location: 'Pune, India',
      tools: ['PyTorch'],
      metrics: [{ value: '0.23', unit: 'WER', context: 'word error rate' }],
      claims: ['Fine-tuned Whisper'],
    },
  ],
  projects: [
    { id: 'interviewkit', name: 'InterviewKit AI-Based Interview System', tools: ['Flask'] },
  ],
}

function state(patch: Partial<FactsState> = {}): FactsState {
  return {
    facts: FACTS,
    yaml: 'confirmed: true\n',
    project_files: {},
    locked: ['InterviewKit AI-Based Interview System'],
    uncovered: [],
    ...patch,
  }
}

describe('Knowledge page', () => {
  it('edits skills and experience details and saves them', async () => {
    const api = baseApi()
    api.on('GET', '/facts', state())
    api.on('PUT', '/facts', state({ yaml: 'saved\n' }))
    renderRoute('/knowledge')

    const input = await screen.findByLabelText('Programming Languages')
    expect(screen.getByRole('button', { name: /save changes/i })).toBeDisabled()
    fireEvent.change(input, { target: { value: 'Rust' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(screen.getByText('Unsaved')).toBeInTheDocument()

    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Experience' }), { button: 0 })
    expect(await screen.findByText(/Example Speech Lab/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Research Intern details'), {
      target: { value: 'Labelled 2,400 clips.' },
    })
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))
    await waitFor(() => {
      const put = api.calls.find((c) => c.method === 'PUT' && c.path === '/facts')
      expect(put?.body).toMatchObject({
        facts: {
          skills: { 'Programming Languages': ['Python', 'Rust'] },
          experience: [{ details: 'Labelled 2,400 clips.' }],
        },
        project_files: {},
      })
    })
  })

  it('adds a project with its own description file', async () => {
    const api = baseApi()
    api.on('GET', '/facts', state())
    api.on('PUT', '/facts', state({ yaml: 'saved\n' }))
    renderRoute('/knowledge')
    fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Projects' }), { button: 0 })
    expect(await screen.findByText('on every CV')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove InterviewKit AI-Based Interview System' }),
    ).not.toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('New project name'), {
      target: { value: 'Voice Search' },
    })
    fireEvent.click(screen.getByRole('button', { name: /add project/i }))
    fireEvent.change(await screen.findByLabelText('Voice Search description'), {
      target: { value: '# Voice Search\n\nSemantic search over podcasts.' },
    })
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))
    await waitFor(() => {
      const put = api.calls.find((c) => c.method === 'PUT' && c.path === '/facts')
      expect(put?.body).toMatchObject({
        facts: {
          projects: [
            { id: 'interviewkit' },
            { id: 'voice-search', source_file: 'voice-search.md' },
          ],
        },
        project_files: { 'voice-search.md': '# Voice Search\n\nSemantic search over podcasts.' },
      })
    })
  })

  it('removes a project only after the confirm dialog', async () => {
    const api = baseApi()
    api.on(
      'GET',
      '/facts',
      state({
        facts: { ...FACTS, projects: [...FACTS.projects, { id: 'demo', name: 'Demo', tools: [] }] },
      }),
    )
    renderRoute('/knowledge')
    fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Projects' }), { button: 0 })
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Demo' }))
    const dialog = await screen.findByRole('dialog', { name: 'Remove Demo?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(screen.queryByLabelText('Name of Demo')).not.toBeInTheDocument())
    expect(screen.getByText('Unsaved')).toBeInTheDocument()
  })

  it('saves the raw YAML', async () => {
    const api = baseApi()
    api.on('GET', '/facts', state())
    api.on('PUT', '/facts/yaml', state({ yaml: 'confirmed: true\n# mine\n' }))
    renderRoute('/knowledge')
    fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Advanced (YAML)' }), { button: 0 })
    const editor = await screen.findByLabelText('facts.yaml')
    fireEvent.change(editor, { target: { value: 'confirmed: true\n# mine\n' } })
    fireEvent.click(screen.getByRole('button', { name: /save yaml/i }))
    await waitFor(() => {
      const put = api.calls.find((c) => c.path === '/facts/yaml')
      expect(put?.body).toEqual({ text: 'confirmed: true\n# mine\n' })
    })
  })
})

describe('knowledge helpers', () => {
  it('makes ids and new projects', () => {
    expect(slugify('Voice Search (v2) für Ärzte')).toBe('voice-search-v2-fur-arzte')
    expect(uniqueId('demo', ['demo', 'demo-2'])).toBe('demo-3')
    const project = newProject(' Demo ', {
      ...FACTS,
      projects: [{ id: 'demo', name: 'Demo', tools: [] }],
    })
    expect(project).toMatchObject({ id: 'demo-2', name: 'Demo', source_file: 'demo-2.md' })
  })

  it('drops blank rows and empty text before saving', () => {
    const clean = cleanFacts({
      ...FACTS,
      experience: [
        {
          ...FACTS.experience[0],
          metrics: [
            { value: '0.23', unit: ' ', context: 'WER' },
            { value: '', unit: '', context: '' },
          ],
          claims: ['  Fine-tuned Whisper ', ''],
          details: '   ',
        },
      ],
      notes: [
        { id: 'note', title: '', text: '' },
        { id: 'note-2', title: 'Courses', text: 'MLOps' },
      ],
    })
    expect(clean.experience[0]).toMatchObject({
      metrics: [{ value: '0.23', unit: null, context: 'WER' }],
      claims: ['Fine-tuned Whisper'],
      details: null,
    })
    expect(clean.notes).toEqual([{ id: 'note-2', title: 'Courses', text: 'MLOps' }])
  })
})
