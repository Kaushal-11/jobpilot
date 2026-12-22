import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { baseApi, HttpError, makeJob, renderRoute, stubEventSource } from '../test/harness'
import type { CvChatMessage, CvContent, CvState } from '../lib/types'

beforeEach(() => {
  stubEventSource()
})

const CONTENT: CvContent = {
  role: 'AI Engineer',
  projects: [
    {
      kind: 'InterviewKit',
      name: 'InterviewKit AI-Based Interview System',
      tech: 'NLP, LLM',
      bullets: [
        'Assembled an interview platform for 120 mock interviews',
        'Layered speech analytics at 70% accuracy',
      ],
      removed: false,
    },
  ],
  experiences: [
    {
      role: 'Research Intern',
      org: 'Example Institute of Technology',
      dates: '02/2026 -- 06/2026',
      location: 'Pune, India',
      tech: 'PyTorch, Scipy',
      bullets: ['Tuned Whisper-Small to **0.23 WER** on a 9-hour benchmark'],
    },
  ],
  skills: [
    { label: 'Concepts', items: 'Machine Learning, NLP', locked: false },
    { label: 'Spoken Languages', items: 'English (Fluent), German (B1)', locked: true },
  ],
}

function state(patch: Partial<CvState> = {}): CvState {
  return {
    content: CONTENT,
    language: 'en',
    version: {
      number: 1,
      source: 'agent',
      note: 'Tailored by the agent.',
      pages: 1,
      passed: true,
      problems: [],
      created_at: '2026-12-15T09:00:00Z',
    },
    checks: {
      fields: {},
      projects: [{ index: 0, kind: 'InterviewKit', words: 16, low: 30, high: 40 }],
      problems: [],
      warnings: [],
      errors: 0,
    },
    pdf: 'Alex_Example_CV.pdf',
    pages: 1,
    passed: true,
    ...patch,
  }
}

function setup(chat: CvChatMessage[] = [], cv: CvState = state()) {
  const api = baseApi()
  api.on('GET', '/jobs/7', makeJob({ id: 7, role: 'ML Engineer', company: 'Lumora' }))
  api.on('GET', '/jobs/7/cv', cv)
  api.on('GET', '/jobs/7/cv/chat', chat)
  api.on('POST', '/jobs/7/cv/check', {
    fields: {
      'experience.0.bullet.0': {
        words: 4,
        verb: 'tuned',
        issues: [
          { rule: 'has-number', message: 'No number (metric, scale or count).', severity: 'error' },
        ],
      },
    },
    projects: [],
    problems: [],
    warnings: [],
    errors: 1,
  })
  api.on('PUT', '/jobs/7/cv', (body: { content: CvContent }) =>
    state({
      content: body.content,
      version: { ...state().version, number: 2, source: 'manual', note: null },
    }),
  )
  renderRoute('/jobs/7/cv')
  return api
}

describe('CvEditorPage', () => {
  it('edits a bullet with live checks and saves it', async () => {
    const api = setup()
    const bullet = await screen.findByRole('textbox', { name: 'Research Intern bullet 1' })
    expect(screen.getByText(/The InterviewKit project keeps its name/)).toBeInTheDocument()
    expect(screen.getByText('English (Fluent), German (B1)')).toBeInTheDocument()
    expect(screen.getByText('16 / 30-40 words')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /save & compile/i })).toBeDisabled()

    fireEvent.change(bullet, { target: { value: 'Tuned Whisper-Small' } })
    expect(screen.getByText('Unsaved')).toBeInTheDocument()
    expect(await screen.findByText('No number (metric, scale or count).')).toBeInTheDocument()
    expect(screen.getByText('1 to fix')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /save & compile/i }))
    await waitFor(() => {
      const put = api.calls.find((c) => c.method === 'PUT')
      expect(put?.body).toMatchObject({
        source: 'manual',
        content: { experiences: [{ bullets: ['Tuned Whisper-Small'] }] },
      })
    })
    expect(await screen.findByRole('button', { name: 'v2' })).toBeInTheDocument()
    expect(screen.queryByText('Unsaved')).not.toBeInTheDocument()
  })

  it('rewrites a field from a picked option', async () => {
    const api = setup()
    api.on('POST', '/jobs/7/cv/rewrite', {
      field: 'project.0.bullet.1',
      options: [
        {
          text: 'Added speech analytics at 70% accuracy',
          evidence: ['projects:interviewkit'],
          note: 'shorter',
          check: { words: 6, verb: 'added', issues: [] },
        },
      ],
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Rewrite InterviewKit bullet 2' }))
    fireEvent.click(screen.getByRole('button', { name: 'Shorter' }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.path === '/jobs/7/cv/rewrite')
      expect(call?.body).toMatchObject({ field: 'project.0.bullet.1', instruction: 'Shorter' })
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Use option 1' }))
    expect(screen.getByRole('textbox', { name: 'InterviewKit bullet 2' })).toHaveValue(
      'Added speech analytics at 70% accuracy',
    )
    fireEvent.click(screen.getByRole('button', { name: /save & compile/i }))
    await waitFor(() =>
      expect(api.calls.find((c) => c.method === 'PUT')?.body).toMatchObject({ source: 'rewrite' }),
    )
  })

  it('applies an edit the chat proposed', async () => {
    const message: CvChatMessage = {
      id: 3,
      role: 'assistant',
      text: 'PyTorch goes first.',
      edits: [
        {
          field: 'skill.0',
          text: 'NLP, Machine Learning',
          evidence: [],
          why: 'JD order',
          status: 'proposed',
        },
      ],
      created_at: '2026-12-15T09:05:00Z',
    }
    const api = setup([message])
    api.on('PATCH', '/jobs/7/cv/chat/3/edits/0', {
      ...message,
      edits: [{ ...message.edits[0], status: 'applied' }],
    })
    api.on('POST', '/jobs/7/cv/chat', { ...message, id: 5, edits: [] })
    fireEvent.mouseDown(await screen.findByRole('tab', { name: /chat/i }), { button: 0 })
    expect(await screen.findByText('PyTorch goes first.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Apply the edit to Skills: Concepts' }))
    expect(screen.getByRole('textbox', { name: 'Skills: Concepts' })).toHaveValue(
      'NLP, Machine Learning',
    )
    await waitFor(() =>
      expect(api.calls.find((c) => c.method === 'PATCH')?.body).toEqual({ status: 'applied' }),
    )
    expect(await screen.findByText('Applied to the draft')).toBeInTheDocument()

    const box = screen.getByRole('textbox', { name: 'Message to the CV assistant' })
    fireEvent.change(box, { target: { value: 'Shorter MediBot bullets' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    await waitFor(() => {
      const post = api.calls.find((c) => c.method === 'POST' && c.path === '/jobs/7/cv/chat')
      expect(post?.body).toMatchObject({ message: 'Shorter MediBot bullets' })
    })
  })

  it('shows versions with their diff and restores one', async () => {
    const v2 = { ...state().version, number: 2, source: 'manual' as const, note: 'PyTorch first' }
    const api = setup([], state({ version: v2 }))
    api.on('GET', '/jobs/7/cv/versions', [
      { ...state().version, number: 2, source: 'manual', note: 'PyTorch first' },
      state().version,
    ])
    api.on('GET', '/jobs/7/cv/versions/2/diff', [
      {
        location: 'Role',
        words_added: 1,
        words_removed: 1,
        chunks: [
          { op: 'delete', text: 'AI' },
          { op: 'insert', text: 'ML' },
        ],
      },
    ])
    api.on('GET', '/jobs/7/cv/versions/1/diff', [])
    api.on(
      'POST',
      '/jobs/7/cv/versions/1/restore',
      state({ version: { ...state().version, number: 3, source: 'restore' } }),
    )

    fireEvent.click(await screen.findByRole('button', { name: 'v2' }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('Role')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: /^v1/ }))
    expect(await within(dialog).findByText('No differences')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: /restore v1/i }))
    await waitFor(() =>
      expect(api.calls.some((c) => c.path === '/jobs/7/cv/versions/1/restore')).toBe(true),
    )
    expect(await screen.findByRole('button', { name: 'v3' })).toBeInTheDocument()
  })

  it('asks in its own dialog before a restore drops unsaved edits', async () => {
    const v2 = { ...state().version, number: 2, source: 'manual' as const, note: 'PyTorch first' }
    const api = setup([], state({ version: v2 }))
    api.on('GET', '/jobs/7/cv/versions', [v2, state().version])
    api.on('GET', '/jobs/7/cv/versions/2/diff', [])
    api.on('GET', '/jobs/7/cv/versions/1/diff', [])
    api.on('POST', '/jobs/7/cv/versions/1/restore', state({ version: { ...v2, number: 3 } }))

    const bullet = await screen.findByRole('textbox', { name: 'Research Intern bullet 1' })
    fireEvent.change(bullet, { target: { value: 'Tuned Whisper-Small to 0.23 WER' } })
    fireEvent.click(screen.getByRole('button', { name: 'v2' }))
    const versions = await screen.findByRole('dialog')
    fireEvent.click(await within(versions).findByRole('button', { name: /^v1/ }))
    fireEvent.click(within(versions).getByRole('button', { name: /restore v1/i }))

    const ask = await screen.findByRole('dialog', { name: 'Restore v1?' })
    fireEvent.click(within(ask).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Restore v1?' })).not.toBeInTheDocument(),
    )
    expect(api.calls.some((c) => c.path.endsWith('/restore'))).toBe(false)

    fireEvent.click(within(versions).getByRole('button', { name: /restore v1/i }))
    const again = await screen.findByRole('dialog', { name: 'Restore v1?' })
    fireEvent.click(within(again).getByRole('button', { name: 'Restore' }))
    await waitFor(() =>
      expect(api.calls.some((c) => c.path === '/jobs/7/cv/versions/1/restore')).toBe(true),
    )
  })

  it('explains when the CV cannot be edited', async () => {
    const api = baseApi()
    api.on('GET', '/jobs/8', makeJob({ id: 8 }))
    api.on('GET', '/jobs/8/cv', new HttpError(409, 'This job has no tailored CV yet.'))
    renderRoute('/jobs/8/cv')
    expect(await screen.findByText('The CV cannot be edited right now')).toBeInTheDocument()
    expect(screen.getByText('This job has no tailored CV yet.')).toBeInTheDocument()
  })
})
