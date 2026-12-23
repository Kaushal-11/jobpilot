import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { deadlineLabel, jobDates, sortJobs } from '../lib/priority'
import type { Job } from '../lib/types'
import { baseApi, makeJob, renderRoute } from '../test/harness'

const NOW = new Date(2026, 11, 23, 12, 0)

afterEach(() => window.localStorage.clear())

describe('priority helpers', () => {
  it('labels deadlines by calendar days', () => {
    expect(deadlineLabel('2026-12-26', NOW)).toEqual({ text: 'in 3 days', tone: 'soon' })
    expect(deadlineLabel('2026-12-23', NOW)).toEqual({ text: 'today', tone: 'soon' })
    expect(deadlineLabel('2026-12-24', NOW).text).toBe('tomorrow')
    expect(deadlineLabel('2027-01-15', NOW).tone).toBe('later')
    expect(deadlineLabel('2026-12-20', NOW)).toEqual({ text: 'passed', tone: 'passed' })
  })

  it('takes the JD dates first and fills gaps from the listing', () => {
    const job = makeJob({
      listing: { dates: { posted: '2026-12-01', apply_by: '2027-01-31', start: 'ab sofort' } },
      jd_extract: {
        company: 'X',
        role: 'Y',
        location: null,
        language: 'de',
        cover_letter_required: false,
        required_skills: [],
        preferred_skills: [],
        dates: { posted: null, apply_by: '2027-01-15', start: null },
      },
    })
    expect(jobDates(job)).toEqual({
      posted: '2026-12-01',
      apply_by: '2027-01-15',
      start: 'ab sofort',
    })
  })

  it('sorts by priority, then the nearest open deadline, then newest', () => {
    const a = makeJob({ id: 1, priority: 8, listing: { dates: { apply_by: '2027-02-01' } } })
    const b = makeJob({ id: 2, priority: 8, listing: { dates: { apply_by: '2026-12-28' } } })
    const c = makeJob({ id: 3, priority: 9 })
    const d = makeJob({ id: 4, priority: 8, listing: { dates: { apply_by: '2026-12-01' } } })
    expect(sortJobs([a, b, c, d], 'priority', NOW).map((j) => j.id)).toEqual([3, 2, 1, 4])
    expect(sortJobs([a, b, c, d], 'deadline', NOW).map((j) => j.id)).toEqual([2, 1, 4, 3])
  })
})

function rowTitles(table: HTMLElement): string[] {
  return within(table)
    .getAllByRole('link')
    .map((link) => link.textContent ?? '')
}

describe('Priorities page', () => {
  const jobs: Job[] = [
    makeJob({ id: 11, role: 'Speech Engineer', priority: 5 }),
    makeJob({ id: 12, role: 'NLP Werkstudent', priority: 9 }),
    makeJob({ id: 13, role: 'Unrated Role', priority: null }),
    makeJob({ id: 14, role: 'Skipped Role', priority: 10, status: 'skipped' }),
  ]

  it('lists rated jobs by priority and unrated ones below', async () => {
    baseApi(jobs)
    renderRoute('/priorities')
    const rated = await screen.findByRole('table', { name: 'Rated jobs' })
    expect(rowTitles(rated)).toEqual(['NLP Werkstudent', 'Speech Engineer'])
    const unrated = screen.getByRole('table', { name: 'Jobs not rated yet' })
    expect(rowTitles(unrated)).toEqual(['Unrated Role'])
    expect(screen.queryByText('Skipped Role')).toBeNull()
  })

  it('shows skipped jobs only after the toggle', async () => {
    baseApi(jobs)
    renderRoute('/priorities')
    fireEvent.click(await screen.findByRole('button', { name: 'Show 1 finished and skipped' }))
    const rated = screen.getByRole('table', { name: 'Rated jobs' })
    expect(rowTitles(rated)[0]).toBe('Skipped Role')
    expect(window.localStorage.getItem('jobpilot.priorityShowFinished')).toBe('1')
  })

  it('saves a priority change with PATCH', async () => {
    const api = baseApi(jobs)
    api.on('PATCH', '/jobs/13', { ...jobs[2], priority: 7 })
    renderRoute('/priorities')
    fireEvent.change(await screen.findByLabelText('Priority for Unrated Role'), {
      target: { value: '7' },
    })
    await waitFor(() =>
      expect(api.calls).toContainEqual({
        method: 'PATCH',
        path: '/jobs/13',
        body: { priority: 7 },
      }),
    )
  })

  it('filters by role or company', async () => {
    baseApi(jobs)
    renderRoute('/priorities')
    fireEvent.change(await screen.findByLabelText('Filter by role or company'), {
      target: { value: 'speech' },
    })
    expect(screen.getByText('Speech Engineer')).toBeTruthy()
    expect(screen.queryByText('NLP Werkstudent')).toBeNull()
  })
})
