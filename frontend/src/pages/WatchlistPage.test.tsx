import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { baseApi, makeJob, renderRoute } from '../test/harness'
import type { WatchlistCompany } from '../lib/types'

function company(patch: Partial<WatchlistCompany>): WatchlistCompany {
  return {
    id: 1,
    company: 'Lumora Audio',
    careers_url: 'https://jobs.ashbyhq.com/lumora',
    careers_source_url: 'added by you',
    ats: 'ashby',
    active: true,
    locations: 'Munich',
    last_checked_at: new Date().toISOString(),
    last_status: 'ok',
    last_error: null,
    last_found: 12,
    last_new_job_ids: [],
    created_at: new Date().toISOString(),
    ...patch,
  }
}

const COMPANIES = [
  company({ id: 1, last_new_job_ids: [41, 42] }),
  company({
    id: 2,
    company: 'Vexa Robotics',
    careers_url: 'https://vexa.example/careers',
    ats: 'html',
    last_status: 'error',
    last_error: 'Careers page could not be read.',
  }),
  company({
    id: 3,
    company: 'Norda AI',
    careers_url: null,
    ats: 'html',
    last_checked_at: null,
    last_status: null,
    last_found: null,
  }),
  company({
    id: 4,
    company: 'Orbis Consulting',
    careers_url: 'https://orbis.example/careers',
    ats: 'html',
    last_status: 'manual',
    last_error: 'Open the page and check it yourself. The listings load with JavaScript.',
  }),
]

function setup() {
  const api = baseApi()
  api.on('GET', '/watchlist', COMPANIES)
  api.on('GET', '/watchlist/run', { started: false, running: false })
  renderRoute('/watchlist')
  return api
}

describe('WatchlistPage', () => {
  it('shows how many postings match and lists all jobs of a company', async () => {
    const ids = [41, 42, 43, 44, 45, 46, 47]
    const api = baseApi(
      ids.map((id) =>
        makeJob({
          id,
          role: `Werkstudent KI ${id}`,
          company: 'Lumora Audio',
          status: id === 47 ? 'skipped' : 'new',
        }),
      ),
    )
    api.on('GET', '/watchlist', [company({ id: 1, last_matched: 3, last_new_job_ids: ids })])
    api.on('GET', '/watchlist/run', { started: false, running: false })
    renderRoute('/watchlist')
    const lumora = (await screen.findByText('Lumora Audio')).closest('li')!
    expect(within(lumora).getByText(/3 match your rules/)).toBeInTheDocument()
    expect(within(lumora).getByRole('link', { name: '#45' })).toBeInTheDocument()
    expect(within(lumora).queryByRole('link', { name: '#46' })).not.toBeInTheDocument()
    expect(within(lumora).getByText('+2 more')).toBeInTheDocument()

    fireEvent.click(
      await within(lumora).findByRole('button', { name: /All jobs from Lumora Audio \(7\)/ }),
    )
    const dialog = await screen.findByRole('dialog', { name: 'Jobs at Lumora Audio' })
    expect(within(dialog).getAllByRole('row')).toHaveLength(8) // header + 7 jobs
    expect(within(dialog).getByRole('link', { name: 'Werkstudent KI 46' })).toHaveAttribute(
      'href',
      '/jobs/46',
    )
    expect(within(dialog).getByText('Skipped')).toBeInTheDocument()
  })

  it('asks in its own dialog before removing a company', async () => {
    const api = setup()
    api.on('DELETE', '/watchlist/2', undefined)
    const vexa = (await screen.findByText('Vexa Robotics')).closest('li')!
    fireEvent.click(within(vexa).getByRole('button', { name: 'Remove Vexa Robotics' }))

    const dialog = await screen.findByRole('dialog', { name: 'Remove Vexa Robotics?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(api.calls.some((c) => c.method === 'DELETE')).toBe(false)

    fireEvent.click(within(vexa).getByRole('button', { name: 'Remove Vexa Robotics' }))
    const again = await screen.findByRole('dialog', { name: 'Remove Vexa Robotics?' })
    fireEvent.click(within(again).getByRole('button', { name: 'Remove' }))
    await waitFor(() =>
      expect(api.calls.some((c) => c.method === 'DELETE' && c.path === '/watchlist/2')).toBe(true),
    )
  })

  it('shows the last check, new matches, problems and missing links', async () => {
    setup()
    const lumora = (await screen.findByText('Lumora Audio')).closest('li')!
    expect(within(lumora).getByText(/12 postings/)).toBeInTheDocument()
    expect(within(lumora).getByRole('link', { name: '#41' })).toHaveAttribute('href', '/jobs/41')

    const vexa = screen.getByText('Vexa Robotics').closest('li')!
    expect(within(vexa).getByText('Careers page could not be read.')).toBeInTheDocument()

    const norda = screen.getByText('Norda AI').closest('li')!
    expect(within(norda).getByRole('button', { name: /find link/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /find careers links \(2\)/i })).toBeInTheDocument()

    const orbis = screen.getByText('Orbis Consulting').closest('li')!
    expect(within(orbis).getByText('check yourself')).toBeInTheDocument()
    expect(within(orbis).getByText(/load with JavaScript/)).toBeInTheDocument()
    expect(within(orbis).getByRole('button', { name: /find another link/i })).toBeInTheDocument()
  })

  it('filters to companies with problems', async () => {
    setup()
    fireEvent.click(await screen.findByRole('tab', { name: 'Problems (1)' }))
    expect(screen.getByText('Vexa Robotics')).toBeInTheDocument()
    expect(screen.queryByText('Lumora Audio')).not.toBeInTheDocument()
  })

  it('checks one company and starts a full check', async () => {
    const api = setup()
    api.on('POST', '/watchlist/1/check', {
      status: 'ok',
      found: 12,
      matched: 2,
      created: [43],
      error: null,
      company: COMPANIES[0],
    })
    api.on('POST', '/watchlist/check', { started: true, running: true })

    const lumora = (await screen.findByText('Lumora Audio')).closest('li')!
    fireEvent.click(within(lumora).getByRole('button', { name: /check now/i }))
    await waitFor(() =>
      expect(api.calls.some((c) => c.method === 'POST' && c.path === '/watchlist/1/check')).toBe(
        true,
      ),
    )

    fireEvent.click(screen.getByRole('button', { name: /check all now/i }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.method === 'POST' && c.path === '/watchlist/check')
      expect(call?.body).toEqual({ force: true, manual: true })
    })
  })

  it('adds a company without a careers link', async () => {
    const api = setup()
    api.on('POST', '/watchlist', company({ id: 9, company: 'Kestrel Labs', careers_url: null }))
    fireEvent.change(await screen.findByLabelText('Company'), {
      target: { value: 'Kestrel Labs' },
    })
    fireEvent.click(screen.getByRole('button', { name: /^add$/i }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.method === 'POST' && c.path === '/watchlist')
      expect(call?.body).toEqual({
        company: 'Kestrel Labs',
        careers_url: null,
        ats: 'html',
        active: true,
      })
    })
  })
})
