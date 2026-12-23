import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import {
  cleanFacts,
  draftProblems,
  mergeTools,
  newProject,
  pointsToText,
  slugify,
  uniqueId,
} from '../lib/knowledge'
import type { Facts, FactsState } from '../lib/types'
import { baseApi, renderRoute } from '../test/harness'

const FACTS: Facts = {
  confirmed: true,
  updated: '2026-12-20',
  person: { name: 'Alex Example', location: 'Berlin', languages: { English: 'Fluent' } },
  education: [{ institution: 'EUT', degree: 'MSc AI', dates: '2026 -- Present' }],
  skills: { 'Programming Languages': ['Python'], Concepts: ['NLP'] },
  experience: [
    {
      id: 'speech-lab',
      role: 'Research Intern',
      org: 'Example Speech Lab',
      dates: '02/2026 -- 06/2026',
      location: 'Pune, India',
      tools: ['PyTorch'],
      description: '- Fine-tuned Whisper\n- word error rate: 0.23 WER',
    },
  ],
  projects: [
    {
      id: 'interviewkit',
      name: 'InterviewKit AI-Based Interview System',
      tools: ['Flask'],
      description: 'An AI interview platform.',
    },
  ],
  certifications: [{ name: 'Deep Learning', date: '2024', detail: 'Coursera' }],
  hackathons: [],
  publications: [],
}

function state(patch: Partial<FactsState> = {}): FactsState {
  return { facts: FACTS, cv_skill_labels: ['Programming Languages'], uncovered: [], ...patch }
}

const tab = async (name: string) =>
  fireEvent.mouseDown(await screen.findByRole('tab', { name }), { button: 0 })

const putBody = (api: ReturnType<typeof baseApi>) =>
  api.calls.find((c) => c.method === 'PUT' && c.path === '/facts')?.body as { facts: Facts }

describe('Knowledge page', () => {
  it('edits a description and adds a skill category, then saves', async () => {
    const api = baseApi()
    api.on('GET', '/facts', state())
    api.on('PUT', '/facts', state())
    renderRoute('/knowledge')

    await tab('Experience')
    const box = await screen.findByLabelText('Research Intern, Example Speech Lab description')
    expect(screen.getByRole('button', { name: /save changes/i })).toBeDisabled()
    fireEvent.change(box, { target: { value: 'Labelled 2,400 clips. Used Praat.' } })
    expect(screen.getByText('Unsaved')).toBeInTheDocument()
    expect(screen.queryByText(/add metric/i)).not.toBeInTheDocument()

    await tab('Skills')
    expect(await screen.findByText('CV line')).toBeInTheDocument()
    // The CV's own line keeps its name; the user's categories can be renamed or removed.
    expect(screen.queryByLabelText('Category 1 name')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Category 2 name')).toHaveValue('Concepts')
    fireEvent.change(screen.getByLabelText('New category name'), {
      target: { value: 'Speech & Audio' },
    })
    fireEvent.click(screen.getByRole('button', { name: /add category/i }))
    const items = screen.getByLabelText('Speech & Audio items')
    fireEvent.change(items, { target: { value: 'Kaldi' } })
    fireEvent.keyDown(items, { key: 'Enter' })

    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))
    await waitFor(() => expect(putBody(api)).toBeDefined())
    expect(putBody(api).facts).toMatchObject({
      skills: { 'Speech & Audio': ['Kaldi'] },
      experience: [{ description: 'Labelled 2,400 clips. Used Praat.' }],
    })
  })

  it('adds and removes projects freely', async () => {
    const api = baseApi()
    api.on('GET', '/facts', state())
    api.on('PUT', '/facts', state())
    renderRoute('/knowledge')
    await tab('Projects')
    expect(await screen.findByText(/picks the 3 projects/)).toBeInTheDocument()
    expect(screen.queryByText('on every CV')).not.toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('New project name'), {
      target: { value: 'Voice Search' },
    })
    fireEvent.click(screen.getByRole('button', { name: /add project/i }))
    fireEvent.change(await screen.findByLabelText('Voice Search description'), {
      target: { value: '- Indexed 300 hours of audio' },
    })

    fireEvent.click(
      screen.getByRole('button', { name: 'Remove InterviewKit AI-Based Interview System' }),
    )
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))

    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))
    await waitFor(() => expect(putBody(api)).toBeDefined())
    expect(putBody(api).facts.projects).toEqual([
      {
        id: 'voice-search',
        name: 'Voice Search',
        tools: [],
        description: '- Indexed 300 hours of audio',
      },
    ])
  })

  it('organizes a description with Claude after review', async () => {
    const api = baseApi()
    api.on('GET', '/facts', state())
    api.on('POST', '/facts/organize', {
      points: ['Built an AI interview platform', 'Served 100+ users'],
      tools: ['Flask', 'Gemini'],
    })
    renderRoute('/knowledge')
    await tab('Projects')
    fireEvent.click(await screen.findByRole('button', { name: /organize with claude/i }))
    const dialog = await screen.findByRole('dialog')
    const points = await within(dialog).findByLabelText('Organized points')
    expect(points).toHaveValue('- Built an AI interview platform\n- Served 100+ users')
    // Flask is listed already; Gemini is offered as a new tool.
    expect(within(dialog).getByRole('button', { name: /Gemini/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(within(dialog).queryByRole('button', { name: /Flask/ })).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Use this' }))

    expect(
      await screen.findByLabelText('InterviewKit AI-Based Interview System description'),
    ).toHaveValue('- Built an AI interview platform\n- Served 100+ users')
    expect(screen.getByText('Gemini')).toBeInTheDocument()
    const call = api.calls.find((c) => c.path === '/facts/organize')
    expect(call?.body).toEqual({
      text: 'An AI interview platform.',
      kind: 'project',
      title: 'InterviewKit AI-Based Interview System',
    })
  })

  it('edits certifications and the profile, without a YAML tab', async () => {
    const api = baseApi()
    api.on('GET', '/facts', state())
    api.on('PUT', '/facts', state())
    renderRoute('/knowledge')
    expect(await screen.findByRole('tab', { name: 'Hackathons' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Publications' })).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: /yaml/i })).not.toBeInTheDocument()

    await tab('Certifications')
    fireEvent.click(await screen.findByRole('button', { name: /add certification/i }))
    fireEvent.change(screen.getByLabelText('certification 2 name'), {
      target: { value: 'MLOps' },
    })
    await tab('Profile')
    fireEvent.change(await screen.findByLabelText('Location'), {
      target: { value: 'Nuremberg, Germany' },
    })
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))
    await waitFor(() => expect(putBody(api)).toBeDefined())
    expect(putBody(api).facts.certifications?.[1]).toMatchObject({ name: 'MLOps' })
    expect(putBody(api).facts.person.location).toBe('Nuremberg, Germany')
  })
})

describe('knowledge helpers', () => {
  it('makes ids and new projects', () => {
    expect(slugify('Voice Search (v2)')).toBe('voice-search-v2')
    expect(uniqueId('a', ['a', 'a-2'])).toBe('a-3')
    expect(newProject('Demo', FACTS)).toEqual({
      id: 'demo',
      name: 'Demo',
      tools: [],
      description: '',
    })
  })

  it('turns points into lines and merges tools', () => {
    expect(pointsToText(['- One', 'Two'])).toBe('- One\n- Two')
    expect(mergeTools(['Flask'], ['flask', 'Gemini'])).toEqual(['Flask', 'Gemini'])
  })

  it('cleans blank rows before saving and names what blocks a save', () => {
    const clean = cleanFacts({
      ...FACTS,
      skills: { ...FACTS.skills, ' ': ['x'] },
      certifications: [{ name: '', date: '', detail: '' }],
      projects: [{ ...FACTS.projects[0], description: '  ' }],
    })
    expect(clean.skills).not.toHaveProperty(' ')
    expect(clean.certifications).toEqual([])
    expect(clean.projects[0].description).toBeNull()
    expect(draftProblems({ ...FACTS, projects: [{ ...FACTS.projects[0], name: ' ' }] })).toEqual([
      'A project has no name.',
    ])
  })
})
