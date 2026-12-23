import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import {
  baseApi,
  type FakeApi,
  makeEvent,
  makeJob,
  renderRoute,
  stubEventSource,
} from '../test/harness'
import type { Answer, Draft, GapReport, Job, TailorReport } from '../lib/types'

const GAP: GapReport = {
  summary: 'Strong speech match; ONNX is missing.',
  skills: [
    {
      skill: 'PyTorch',
      kind: 'required',
      status: 'matched',
      evidence: ['experience:lab'],
      note: null,
    },
    { skill: 'ONNX', kind: 'preferred', status: 'missing', evidence: [], note: 'Not in facts.' },
  ],
  slot1: { project_id: null, reason: 'No project files yet.' },
  cvrole: 'Machine Learning Engineer',
  suggested_edits: [],
  questions: [],
  match_score: 77,
  warnings: ['cv/projects/ is empty, so project slot 1 is removed.'],
}

const TAILOR: TailorReport = {
  language: 'en',
  tex_path: 'D:\\out\\9\\Alex_Example_CV.tex',
  pdf_path: 'D:\\out\\9\\Alex_Example_CV.pdf',
  pages: 1,
  passed: true,
  problems: [],
  warnings: [],
  attempts: [{ number: 1, problems: [], pages: 1 }],
  cvrole: 'Machine Learning Engineer',
  fact_check: [
    {
      location: 'MediBot bullet 1',
      text: 'Built RAG over 20+ reports',
      evidence: ['projects:medibot'],
      ok: true,
      problems: [],
    },
  ],
  diff: [
    {
      location: 'Role',
      words_added: 2,
      words_removed: 1,
      chunks: [
        { op: 'delete', text: 'AI Engineer' },
        { op: 'insert', text: 'Machine Learning Engineer' },
      ],
    },
  ],
}

function answer(patch: Partial<Answer>): Answer {
  return {
    id: 1,
    job_id: 9,
    question: 'Have you used ONNX?',
    why: 'Preferred skill',
    skill: 'ONNX',
    answer: null,
    created_at: '2026-12-14T10:00:00Z',
    answered_at: null,
    ...patch,
  }
}

function setup(job: Job, answers: Answer[] = [], drafts: Draft[] = []): FakeApi {
  const api = baseApi([job])
  api.on('GET', `/jobs/${job.id}`, job)
  api.on('GET', `/jobs/${job.id}/events`, [
    makeEvent({
      id: 1,
      job_id: job.id,
      from_status: null,
      to_status: 'new',
      message: 'Job added (link).',
    }),
    makeEvent({
      id: 2,
      job_id: job.id,
      from_status: 'analyzing',
      to_status: job.status,
      message: 'Gap report saved.',
    }),
  ])
  api.on('GET', `/jobs/${job.id}/answers`, answers)
  api.on('GET', `/jobs/${job.id}/drafts`, drafts)
  api.on('GET', `/jobs/${job.id}/contacts`, [])
  return api
}

beforeEach(() => {
  stubEventSource()
})

describe('Job detail', () => {
  it('shows the header, timeline, gap report and highlighted JD', async () => {
    const job = makeJob({
      id: 9,
      status: 'analyzing',
      jd_text: 'You know PyTorch. ONNX is a plus.',
      gap_report: GAP,
    })
    setup(job)
    renderRoute('/jobs/9')
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(
      'Machine Learning Engineer, Speech',
    )
    expect(screen.getAllByRole('img', { name: 'Match score 77 of 100' })).toHaveLength(2)
    const timeline = await screen.findByRole('list', { name: 'Agent timeline' })
    const items = within(timeline).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('Gap report saved.') // newest first
    expect(screen.getByText(GAP.summary)).toBeInTheDocument()
    expect(screen.getByText(GAP.warnings[0])).toBeInTheDocument()
    const marks = document.querySelectorAll('mark')
    expect([...marks].map((m) => [m.textContent, m.getAttribute('title')])).toEqual([
      ['PyTorch', 'PyTorch: matched'],
      ['ONNX', 'ONNX: missing'],
    ])
  })

  it('answers questions inline and continues only when all are answered', async () => {
    const job = makeJob({ id: 9, status: 'needs_input', gap_report: GAP })
    let answers = [
      answer({ id: 1 }),
      answer({ id: 2, question: 'Used TensorRT?', skill: 'TensorRT' }),
    ]
    const api = setup(job, answers)
    api.on('GET', '/jobs/9/answers', () => answers)
    api.on('PATCH', '/answers/1', (body: unknown) => {
      answers = answers.map((a) =>
        a.id === 1 ? { ...a, answer: (body as { answer: string }).answer } : a,
      )
      return answers[0]
    })
    api.on('PATCH', '/answers/2', (body: unknown) => {
      answers = answers.map((a) =>
        a.id === 2 ? { ...a, answer: (body as { answer: string }).answer } : a,
      )
      return answers[1]
    })
    api.on('POST', '/jobs/9/continue', { job_id: 9, status: 'needs_input', message: 'ok' })
    renderRoute('/jobs/9')

    const proceed = await screen.findByRole('button', { name: '2 questions left' })
    expect(proceed).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Your answer', { selector: '#answer-1' }), {
      target: { value: 'Yes, exported a Whisper model to ONNX.' },
    })
    fireEvent.click(screen.getAllByRole('button', { name: 'Save answer' })[0])
    await screen.findByText('Yes, exported a Whisper model to ONNX.')
    const second = screen.getByText('Used TensorRT?').closest('li')
    expect(second).not.toBeNull()
    fireEvent.click(within(second!).getByRole('button', { name: "I don't have this" }))
    const go = await screen.findByRole('button', { name: 'Continue to tailoring' })
    fireEvent.change(screen.getByLabelText(/Note for tailoring/), {
      target: { value: ' speech first ' },
    })
    fireEvent.click(go)
    await waitFor(() =>
      expect(api.calls.find((c) => c.path === '/jobs/9/continue')?.body).toEqual({
        note: 'speech first',
      }),
    )
    expect(api.calls.find((c) => c.path === '/answers/2')?.body).toEqual({
      answer: "I don't have this.",
    })
  })

  it('in review: approve, rerun a step, and see the CV side by side with the diff', async () => {
    const job = makeJob({ id: 9, status: 'review', gap_report: GAP, tailor_report: TAILOR })
    const api = setup(job)
    api.on('POST', '/jobs/9/approve', { job_id: 9, status: 'review', message: 'ok' })
    api.on('POST', '/jobs/9/rerun', { job_id: 9, status: 'review', message: 'ok' })
    renderRoute('/jobs/9')

    expect(await screen.findByTitle('Master CV')).toHaveAttribute(
      'src',
      expect.stringContaining('/api/cv/master.pdf?lang=en'),
    )
    expect(screen.getByTitle('Tailored CV')).toHaveAttribute(
      'src',
      expect.stringContaining('/api/jobs/9/files/Alex_Example_CV.pdf'),
    )
    fireEvent.click(screen.getByRole('radio', { name: 'Word diff' }))
    expect(screen.getByText('Machine Learning Engineer', { selector: 'ins' })).toBeInTheDocument()
    expect(screen.getByText('AI Engineer', { selector: 'del' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Rerun step' }))
    fireEvent.click(await screen.findByText('Contacts and drafts'))
    await waitFor(() =>
      expect(api.calls.find((c) => c.path === '/jobs/9/rerun')?.body).toEqual({ step: 'contacts' }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/jobs/9/approve')).toBe(true))
    expect(screen.queryByRole('button', { name: /Start|Resume|Retry/ })).not.toBeInTheDocument()
  })

  it('edits the email recipient and creates the Gmail draft', async () => {
    const job = makeJob({ id: 9, status: 'review', tailor_report: TAILOR })
    const email: Draft = {
      id: 31,
      job_id: 9,
      contact_id: null,
      kind: 'email',
      recipient: null,
      subject: 'Application',
      body: 'Dear team, my CV is attached.',
      status: 'text',
      status_message: 'No HR email found.',
      gmail_draft_id: null,
      created_at: '2026-12-14T10:00:00Z',
      updated_at: '2026-12-14T10:00:00Z',
    }
    const note: Draft = {
      ...email,
      id: 32,
      kind: 'linkedin_note',
      recipient: 'https://www.linkedin.com/in/tobias',
      subject: null,
      body: 'Hi Tobias, I applied.',
    }
    const api = setup(job, [], [email, note])
    api.on('PATCH', '/drafts/31', { ...email, recipient: 'hr@lumora.example' })
    api.on('POST', '/drafts/31/gmail', { ...email, status: 'created', gmail_draft_id: 'r-1' })
    renderRoute('/jobs/9')
    fireEvent.mouseDown(await screen.findByRole('tab', { name: 'Letter & drafts' }), { button: 0 })
    expect(await screen.findByText('in/tobias')).toBeInTheDocument()
    expect(screen.getByText('21 / 280 characters')).toBeInTheDocument()
    const create = screen.getByRole('button', { name: 'Create Gmail draft' })
    expect(create).toBeDisabled()
    fireEvent.change(screen.getByLabelText('To'), { target: { value: 'hr@lumora.example' } })
    fireEvent.click(create)
    await waitFor(() => expect(api.calls.some((c) => c.path === '/drafts/31/gmail')).toBe(true))
    expect(api.calls.find((c) => c.path === '/drafts/31')?.body).toEqual({
      recipient: 'hr@lumora.example',
      subject: 'Application',
    })
  })

  it('asks for the JD when the page could not be read', async () => {
    const job = makeJob({ id: 9, status: 'needs_jd' })
    const api = setup(job)
    api.on('POST', '/jobs/9/jd', { job_id: 9, status: 'needs_jd', message: 'ok' })
    renderRoute('/jobs/9')
    const box = await screen.findByLabelText('Job description')
    const submit = screen.getByRole('button', { name: 'Continue with this JD' })
    expect(submit).toBeDisabled()
    fireEvent.change(box, { target: { value: 'Speech engineer wanted. '.repeat(4) } })
    fireEvent.click(submit)
    await waitFor(() => expect(api.calls.some((c) => c.path === '/jobs/9/jd')).toBe(true))
  })

  it('shows a not-found state for a missing job', async () => {
    baseApi()
    renderRoute('/jobs/404')
    expect(await screen.findByText('Job #404 does not exist')).toBeInTheDocument()
  })

  it('shows the job dates and saves a priority from the header', async () => {
    const job = makeJob({
      id: 9,
      priority: null,
      listing: { dates: { posted: '2026-12-01', apply_by: '2099-01-15', start: 'ab sofort' } },
    })
    const api = setup(job)
    api.on('PATCH', '/jobs/9', { ...job, priority: 6 })
    renderRoute('/jobs/9')
    expect(await screen.findByText('Posted 1 Dec 2026')).toBeInTheDocument()
    expect(screen.getByText(/Apply by 15 Jan 2099/)).toBeInTheDocument()
    expect(screen.getByText('Start ab sofort')).toBeInTheDocument()
    fireEvent.change(screen.getAllByLabelText(/Priority for/)[0], { target: { value: '6' } })
    await waitFor(() =>
      expect(api.calls).toContainEqual({ method: 'PATCH', path: '/jobs/9', body: { priority: 6 } }),
    )
  })
})
