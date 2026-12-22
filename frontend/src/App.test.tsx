import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import {
  baseApi,
  FakeEventSource,
  HttpError,
  makeEvent,
  makeJob,
  renderRoute,
  stubEventSource,
} from './test/harness'

beforeEach(() => {
  stubEventSource()
})

describe('App shell', () => {
  it('shows the API status and live indicator', async () => {
    baseApi()
    renderRoute('/')
    expect(await screen.findByText('API connected')).toBeInTheDocument()
    expect(screen.getByText('Connecting')).toBeInTheDocument()
    act(() => FakeEventSource.instances[0].open())
    expect(screen.getByText('Live')).toBeInTheDocument()
    expect(FakeEventSource.instances[0].url).toBe('/api/stream')
  })

  it('shows "API unreachable" when the backend is down', async () => {
    const api = baseApi()
    api.on('GET', '/health', new HttpError(500, 'boom'))
    renderRoute('/')
    expect(await screen.findByText('API unreachable')).toBeInTheDocument()
  })

  it('shows a not-found page for unknown routes', async () => {
    baseApi()
    renderRoute('/nope')
    expect(await screen.findByText('Page not found')).toBeInTheDocument()
  })
})

describe('Pipeline board', () => {
  it('puts jobs in status columns, newest first, and hides skipped jobs', async () => {
    window.localStorage.removeItem('jobpilot.showSkipped')
    baseApi([
      makeJob({ id: 1, role: 'Older new job', created_at: '2026-12-01T09:00:00Z' }),
      makeJob({ id: 2, role: 'Newer new job', created_at: '2026-12-10T09:00:00Z' }),
      makeJob({ id: 3, role: 'Review job', status: 'review', language: 'de' }),
      makeJob({ id: 4, role: 'Skipped job', status: 'skipped' }),
      makeJob({ id: 5, role: 'Failed job', status: 'error' }),
    ])
    renderRoute('/')
    const newColumn = await screen.findByRole('region', { name: /^New/ })
    const titles = (await within(newColumn).findAllByRole('heading', { level: 3 })).map(
      (h) => h.textContent,
    )
    expect(titles).toEqual(['Newer new job', 'Older new job'])
    const review = screen.getByRole('region', { name: /^Review/ })
    expect(within(review).getByText('Review job')).toBeInTheDocument()
    expect(within(review).getByText(/DE/)).toBeInTheDocument()
    expect(screen.getByText(/1 waiting on you/)).toBeInTheDocument()
    expect(screen.getByText(/4 jobs in total/)).toBeInTheDocument() // the skipped one is hidden
    expect(screen.getByRole('button', { name: /Errors \(1\)/ })).toBeInTheDocument()
    expect(screen.queryByText('Skipped job')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Skipped by you/ })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Show 1 skipped' }))
    expect(screen.getByRole('button', { name: /Skipped by you \(1\)/ })).toBeInTheDocument()
    expect(screen.getByText('Skipped job')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Hide 1 skipped' }))
    expect(screen.queryByText('Skipped job')).not.toBeInTheDocument()
    window.localStorage.removeItem('jobpilot.showSkipped')
  })

  it('moves a card live when the agent reports a new status', async () => {
    const job = makeJob({ id: 7, role: 'Live job' })
    const api = baseApi([job])
    renderRoute('/')
    await screen.findByText('Live job')
    api.on('GET', '/jobs', [{ ...job, status: 'needs_input' }])
    act(() =>
      FakeEventSource.instances[0].emit(
        makeEvent({ job_id: 7, from_status: 'analyzing', to_status: 'needs_input' }),
      ),
    )
    const analysis = screen.getByRole('region', { name: /^Analysis/ })
    await waitFor(() => expect(within(analysis).getByText('Live job')).toBeInTheDocument())
    expect(await screen.findByText('Job #7: Needs your answers')).toBeInTheDocument()
  })

  it('shows an empty state with a call to action', async () => {
    baseApi([])
    renderRoute('/')
    expect(await screen.findByText('Nothing on the runway yet')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Add your first job' }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('checks for new jobs now and says when n8n is down', async () => {
    const api = baseApi([])
    api.on('POST', '/checks/now', {
      watchlist: { started: true, running: true, skipped: null },
      alerts_started: false,
      alerts_error: 'n8n is not reachable. Start Docker Desktop (n8n runs in it).',
    })
    renderRoute('/')
    fireEvent.click(await screen.findByRole('button', { name: 'Check now' }))
    expect(await screen.findByText(/Gmail alerts not checked/)).toBeInTheDocument()
    expect(api.calls.some((c) => c.method === 'POST' && c.path === '/checks/now')).toBe(true)
  })

  it('lists jobs waiting on you and filters the board by search', async () => {
    baseApi([
      makeJob({ id: 1, role: 'Speech ML Intern', company: 'Lumora' }),
      makeJob({ id: 2, role: 'Data Engineer', company: 'Vexa' }),
      makeJob({ id: 3, role: 'NLP Werkstudent', status: 'needs_input' }),
    ])
    renderRoute('/')
    const turn = await screen.findByRole('region', { name: /Your turn/ })
    expect(within(turn).getByText(/Answer the questions/)).toBeInTheDocument()

    fireEvent.change(screen.getByPlaceholderText(/Search role/), { target: { value: 'vexa' } })
    const newColumn = screen.getByRole('region', { name: /^New/ })
    await waitFor(() => expect(within(newColumn).queryByText('Speech ML Intern')).toBeNull())
    expect(within(newColumn).getByText('Data Engineer')).toBeInTheDocument()
    expect(screen.getByText(/1 of 3/)).toBeInTheDocument()
  })

  it('skips a new job from its card and offers undo', async () => {
    const api = baseApi([makeJob({ id: 5, role: 'Speech ML Intern' })])
    api.on('POST', '/jobs/5/transition', makeJob({ id: 5, status: 'skipped' }))
    renderRoute('/')
    fireEvent.click(await screen.findByRole('button', { name: /skip/i }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.path === '/jobs/5/transition')
      expect(call?.body).toMatchObject({ to_status: 'skipped' })
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }))
    await waitFor(() =>
      expect(api.calls.filter((c) => c.path === '/jobs/5/transition')).toHaveLength(2),
    )
  })

  it('hides filtered jobs until you show them, then lists them with Restore', async () => {
    const fit = (verdict: 'in' | 'out', score: number, reason: string) => ({
      verdict,
      by: 'claude' as const,
      score,
      job_type: 'werkstudent' as const,
      reason,
      at: '2026-12-14T09:00:00Z',
    })
    const api = baseApi([
      makeJob({ id: 6, role: 'Werkstudent LLM Agents', fit: fit('in', 86, 'Agent work fits.') }),
      makeJob({
        id: 7,
        role: 'Werkstudent KI im Vertrieb',
        status: 'skipped',
        fit: fit('out', 30, 'Sales role, AI only in the name.'),
      }),
      makeJob({ id: 8, role: 'Skipped by hand', status: 'skipped' }),
    ])
    api.on('POST', '/jobs/7/transition', makeJob({ id: 7, status: 'new' }))
    window.localStorage.removeItem('jobpilot.showSkipped')
    renderRoute('/')
    const newColumn = await screen.findByRole('region', { name: /^New/ })
    expect(await within(newColumn).findByText('Fit 86 · Agent work fits.')).toBeInTheDocument()

    expect(screen.getByText(/1 job in total/)).toBeInTheDocument() // skipped jobs not counted
    expect(screen.queryByRole('button', { name: /Filtered out \(1\)/ })).not.toBeInTheDocument()
    expect(screen.queryByText('Fit 30 · Sales role, AI only in the name.')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Show 2 skipped (1 by the filter)' }))
    expect(window.localStorage.getItem('jobpilot.showSkipped')).toBe('1')
    expect(screen.getByRole('button', { name: /Filtered out \(1\)/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Skipped by you \(1\)/ })).toBeInTheDocument()
    expect(screen.getByText('Fit 30 · Sales role, AI only in the name.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /restore/i }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.path === '/jobs/7/transition')
      expect(call?.body).toMatchObject({ to_status: 'new' })
    })
    window.localStorage.removeItem('jobpilot.showSkipped')
  })

  it('switches between the dark and light theme and remembers it', async () => {
    baseApi()
    window.localStorage.removeItem('jobpilot-theme')
    renderRoute('/')
    const toggle = await screen.findByRole('button', { name: /switch to the (light|dark) theme/i })
    const before = document.documentElement.dataset.theme
    fireEvent.click(toggle)
    const after = document.documentElement.dataset.theme
    expect(after).not.toBe(before)
    expect(window.localStorage.getItem('jobpilot-theme')).toBe(after)
  })

  it('opens the shortcut sheet with ?', async () => {
    baseApi([])
    renderRoute('/')
    await screen.findByText('Nothing on the runway yet')
    fireEvent.keyDown(window, { key: '?' })
    expect(await screen.findByRole('dialog', { name: 'Keyboard shortcuts' })).toBeInTheDocument()
  })
})

describe('Command bar', () => {
  it('opens with Ctrl+K, adds a pasted link, starts the agent and opens the job', async () => {
    const api = baseApi()
    const created = makeJob({ id: 42, status: 'new' })
    api.on('POST', '/jobs', created)
    api.on('POST', '/jobs/42/run', { job_id: 42, status: 'new', message: 'ok' })
    api.on('GET', '/jobs/42', created)
    api.on('GET', '/jobs/42/events', [])
    api.on('GET', '/jobs/42/answers', [])
    const { router } = renderRoute('/')
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const input = await screen.findByPlaceholderText(/Paste a job link/)
    fireEvent.change(input, { target: { value: '  https://jobs.lumora.example/ml-42  ' } })
    const add = await screen.findByText('Add job from jobs.lumora.example')
    fireEvent.click(add)
    await waitFor(() => expect(router.state.location.pathname).toBe('/jobs/42'))
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/jobs')?.body).toEqual({
      url: 'https://jobs.lumora.example/ml-42',
    })
    expect(api.calls.some((c) => c.path === '/jobs/42/run')).toBe(true)
  })

  it('sends pasted JD text and opens an existing job on a duplicate link', async () => {
    const api = baseApi()
    api.on('POST', '/jobs', new HttpError(409, 'A job for this URL already exists (id 5).'))
    api.on('GET', '/jobs/5', makeJob({ id: 5 }))
    api.on('GET', '/jobs/5/events', [])
    api.on('GET', '/jobs/5/answers', [])
    const { router } = renderRoute('/')
    fireEvent.keyDown(window, { key: 'K', ctrlKey: true })
    const input = await screen.findByPlaceholderText(/Paste a job link/)
    fireEvent.change(input, { target: { value: 'https://jobs.lumora.example/5' } })
    fireEvent.click(await screen.findByText(/Add job from/))
    await waitFor(() => expect(router.state.location.pathname).toBe('/jobs/5'))
  })

  it('offers a pasted JD only when it is long enough', async () => {
    baseApi()
    renderRoute('/')
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const input = await screen.findByPlaceholderText(/Paste a job link/)
    fireEvent.change(input, { target: { value: 'short text' } })
    expect(await screen.findByText(/at least 50 characters/)).toBeInTheDocument()
    fireEvent.change(input, { target: { value: 'We are hiring a speech engineer. '.repeat(3) } })
    expect(await screen.findByText(/Add job from pasted JD/)).toBeInTheDocument()
  })
})
