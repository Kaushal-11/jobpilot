import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { baseApi, makeJob, renderRoute, stubEventSource } from '../test/harness'
import type { FilterState } from '../lib/types'
import { addTerms, fitBins, fromLines } from '../lib/filters'

beforeEach(() => {
  stubEventSource()
})

function state(patch: Partial<FilterState> = {}): FilterState {
  return {
    config: {
      filter: {
        job_types: ['werkstudent', 'internship'],
        looking_for: 'Working student jobs in LLM agents and speech.',
        min_fit: 60,
        auto_skip: true,
      },
      ai: ['KI', 'machine learning'],
      software: ['software'],
      entry_level: ['werkstudent'],
      exclude: ['senior'],
      locations: { countries: ['Germany'], cities: ['Nürnberg', 'Erlangen'], remote_ok: true },
      ba_enabled: true,
      ba_queries: ['Werkstudent KI'],
      ba_locations: ['Nürnberg'],
    },
    job_types: {
      werkstudent: 'Werkstudent',
      internship: 'Internship',
      part_time: 'Part-time',
      full_time: 'Full-time',
    },
    running: false,
    pending: 3,
    kept: 5,
    filtered_out: 9,
    last_run_at: '2026-12-14T09:00:00Z',
    last_kept: 2,
    last_filtered: 4,
    last_unscored: 0,
    last_paused: null,
    ...patch,
  }
}

describe('FiltersPage', () => {
  it('reads terms one per line or comma separated, without repeats', () => {
    expect(fromLines('KI\n machine learning, LLM\n\nKI')).toEqual(['KI', 'machine learning', 'LLM'])
    expect(addTerms(['KI'], 'ki, LLM')).toEqual(['KI', 'LLM'])
  })

  it('bins fit scores in steps of five', () => {
    const bins = fitBins([0, 62, 64, 100])
    expect(bins).toHaveLength(20)
    expect(bins[12]).toEqual({ from: 60, to: 64, count: 2 })
    expect(bins[19].count).toBe(1)
  })

  it('shows the settings, the last run and the fit preview', async () => {
    const api = baseApi([
      makeJob({
        id: 1,
        fit: {
          verdict: 'in',
          by: 'claude',
          score: 82,
          job_type: 'werkstudent',
          reason: 'ok',
          at: '',
        },
      }),
      makeJob({
        id: 2,
        fit: {
          verdict: 'out',
          by: 'claude',
          score: 40,
          job_type: 'werkstudent',
          reason: 'no',
          at: '',
        },
      }),
    ])
    api.on('GET', '/filter', state())
    renderRoute('/filters')
    expect(await screen.findByRole('heading', { name: 'Filters' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Werkstudent' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(screen.getByRole('button', { name: 'Full-time' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )
    expect(screen.getByRole('button', { name: 'Remove Erlangen from Cities' })).toBeInTheDocument()
    expect(screen.getByText(/kept 2, filtered out 4/)).toBeInTheDocument()
    expect(await screen.findByText(/of 2 scored jobs/)).toBeInTheDocument()
    expect(screen.queryByText('Unsaved changes')).not.toBeInTheDocument()
  })

  it('saves changed settings, then runs the filter', async () => {
    const api = baseApi()
    api.on('GET', '/filter', state())
    api.on('PUT', '/filter/settings', (body: unknown) =>
      state({ config: body as FilterState['config'] }),
    )
    api.on('POST', '/filter/run', state({ running: true }))
    renderRoute('/filters')
    fireEvent.click(await screen.findByRole('button', { name: 'Part-time' }))
    const cities = screen.getByLabelText('Cities')
    fireEvent.change(cities, { target: { value: 'Fürth' } })
    fireEvent.keyDown(cities, { key: 'Enter' })
    fireEvent.click(screen.getByRole('button', { name: 'Remove Erlangen from Cities' }))
    fireEvent.click(screen.getByRole('button', { name: /Strict/ }))
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /filter waiting jobs/i })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: /^save$/i }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.method === 'PUT')
      expect(call?.body).toMatchObject({
        filter: { job_types: ['werkstudent', 'internship', 'part_time'], min_fit: 75 },
        locations: { cities: ['Nürnberg', 'Fürth'] },
      })
    })
    await waitFor(() => expect(screen.queryByText('Unsaved changes')).not.toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: /filter all again/i }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.path === '/filter/run')
      expect(call?.body).toEqual({ refilter: true })
    })
  })
})
