import { describe, expect, it } from 'vitest'
import { makeJob } from '../test/harness'
import { ApiError, duplicateJobId } from './api'
import { checkNowMessage } from './checks'
import { fieldLabel, fieldTexts, plainText, setField, wordDiff } from './cvEditor'
import { highlightJd, termsFor } from './highlight'
import { parseJobInput } from './input'
import { groupJobs, isFilteredOut, jobActions, jobTitle } from './status'
import type { SkillVerdict } from './types'
import { timeAgo } from './utils'
import { guessAts } from './watchlist'
import {
  type BoardFilter,
  EMPTY_FILTER,
  fitLine,
  listingLine,
  sourceOf,
  flightNumber,
  isFiltering,
  matchesFilter,
  yourTurn,
} from './board'
import { TRACK, trackPosition } from './track'
import { moveCardFocus } from '../hooks/useShortcuts'

describe('parseJobInput', () => {
  it('detects a link', () => {
    expect(parseJobInput('  https://jobs.example.com/1?x=2 ')).toEqual({
      kind: 'url',
      url: 'https://jobs.example.com/1?x=2',
    })
  })
  it('treats long text as a JD and short text as a search', () => {
    expect(parseJobInput('a'.repeat(60)).kind).toBe('jd')
    expect(parseJobInput('speech').kind).toBe('short')
    expect(parseJobInput('   ').kind).toBe('empty')
  })
  it('treats a link followed by text as JD text', () => {
    expect(parseJobInput(`https://x.example ${'apply now '.repeat(6)}`).kind).toBe('jd')
  })
  it('rejects hosts without a dot', () => {
    expect(parseJobInput('http://localhost').kind).toBe('short')
  })
})

describe('board grouping and actions', () => {
  it('groups by column and sorts newest first', () => {
    const groups = groupJobs([
      makeJob({ id: 1, status: 'fetching', created_at: '2026-01-01T00:00:00Z' }),
      makeJob({ id: 2, status: 'needs_jd', created_at: '2026-02-01T00:00:00Z' }),
      makeJob({ id: 3, status: 'error' }),
      makeJob({ id: 4, status: 'contacts' }),
    ])
    expect(groups.intake.map((j) => j.id)).toEqual([2, 1])
    expect(groups.error.map((j) => j.id)).toEqual([3])
    expect(groups.tailoring.map((j) => j.id)).toEqual([4])
    expect(groups.done).toEqual([])
  })

  it('allows only the actions the backend accepts', () => {
    expect(jobActions('review')).toMatchObject({ review: true, run: false, skip: true })
    expect(jobActions('new')).toMatchObject({ run: true, runLabel: 'Start' })
    expect(jobActions('error')).toMatchObject({ run: true, runLabel: 'Retry', skip: false })
    expect(jobActions('skipped')).toMatchObject({ restore: true, skip: false, run: false })
    expect(jobActions('needs_jd')).toMatchObject({ pasteJd: true, run: false })
    expect(jobActions('done')).toMatchObject({ run: false, skip: false, review: false })
  })

  it('falls back to the URL host for a title', () => {
    expect(jobTitle(makeJob({ role: null, url: 'https://www.lumora.example/x' }))).toBe(
      'lumora.example',
    )
  })
})

describe('JD highlighting', () => {
  const skills: SkillVerdict[] = [
    { skill: 'PyTorch', kind: 'required', status: 'matched', evidence: [], note: null },
    {
      skill: 'Experience fine-tuning Whisper',
      kind: 'required',
      status: 'partial',
      evidence: [],
      note: null,
    },
    { skill: 'ONNX', kind: 'preferred', status: 'missing', evidence: [], note: null },
  ]

  it('marks whole phrases and falls back to distinctive words', () => {
    const text = 'Use PyTorch daily. Experience fine-tuning Whisper models. ONNX is a plus. pytorch'
    const marked = highlightJd(text, skills).filter((s) => s.status)
    expect(marked.map((s) => [s.text, s.status])).toEqual([
      ['PyTorch', 'matched'],
      ['Experience fine-tuning Whisper', 'partial'],
      ['ONNX', 'missing'],
      ['pytorch', 'matched'],
    ])
    expect(
      highlightJd(text, skills)
        .map((s) => s.text)
        .join(''),
    ).toBe(text)
  })

  it('does not match inside other words', () => {
    const marked = highlightJd('Bonnx and ONNXRuntime', skills).filter((s) => s.status)
    expect(marked).toEqual([])
  })

  it('drops filler words from fallback terms', () => {
    expect(termsFor('2+ years of experience with PyTorch')).toEqual([
      '2+ years of experience with PyTorch',
      'PyTorch',
    ])
  })
})

describe('api helpers', () => {
  it('reads the existing job id from a duplicate error', () => {
    expect(duplicateJobId(new ApiError(409, 'A job for this URL already exists (id 12).'))).toBe(12)
    expect(duplicateJobId(new ApiError(409, 'Job 3 is already running.'))).toBeNull()
    expect(duplicateJobId(new Error('x'))).toBeNull()
  })
})

describe('utils', () => {
  it('formats relative time', () => {
    const now = Date.parse('2026-12-14T12:00:00Z')
    expect(timeAgo('2026-12-14T11:59:30Z', now)).toBe('just now')
    expect(timeAgo('2026-12-14T09:00:00Z', now)).toBe('3 hr. ago')
    expect(timeAgo('2026-12-13T12:00:00Z', now)).toBe('yesterday')
  })

  it('guesses the ATS from a careers URL', () => {
    expect(guessAts('https://boards.greenhouse.io/lumora')).toBe('greenhouse')
    expect(guessAts('https://jobs.lever.co/lumora')).toBe('lever')
    expect(guessAts('https://lumora.jobs.personio.de')).toBe('personio')
    expect(guessAts('https://jobs.ashbyhq.com/lumora')).toBe('ashby')
    expect(guessAts('https://lumora.wd3.myworkdayjobs.com/en-US/careers')).toBe('workday')
    expect(guessAts('https://lumora.example/careers')).toBe('html')
  })
})

describe('board filters and your turn', () => {
  const jobs = [
    makeJob({
      id: 1,
      role: 'Speech ML Intern',
      company: 'Lumora',
      source: 'gmail',
      language: 'de',
    }),
    makeJob({ id: 2, role: 'Data Engineer', company: 'Vexa', source: 'watchlist', language: 'en' }),
    makeJob({
      id: 3,
      role: 'NLP Werkstudent',
      status: 'review',
      updated_at: '2026-12-02T00:00:00Z',
    }),
    makeJob({
      id: 4,
      role: 'ASR Intern',
      status: 'needs_input',
      updated_at: '2026-12-01T00:00:00Z',
    }),
  ]
  it('matches every search word against role, company, place and number', () => {
    const ids = (f: Partial<BoardFilter>) =>
      jobs.filter((j) => matchesFilter(j, { ...EMPTY_FILTER, ...f })).map((j) => j.id)
    expect(ids({ query: 'speech lumora' })).toEqual([1])
    expect(ids({ query: 'intern lumora' })).toEqual([1, 4])
    expect(ids({ query: '#2' })).toEqual([2])
    expect(ids({ source: 'watchlist' })).toEqual([2])
    expect(ids({ language: 'de' })).toEqual([1])
    expect(isFiltering(EMPTY_FILTER)).toBe(false)
  })
  it('lists jobs waiting on you, longest waiting first', () => {
    expect(yourTurn(jobs).map((j) => j.id)).toEqual([4, 3])
    expect(flightNumber(7)).toBe('#007')
  })
  it('places a status on the job track', () => {
    expect(trackPosition('needs_jd')).toBe(0)
    expect(trackPosition('needs_input')).toBe(2)
    expect(trackPosition('done')).toBe(TRACK.length)
    expect(trackPosition('new')).toBe(-1)
  })
})

describe('moveCardFocus', () => {
  it('walks job cards in order and stops at the ends', () => {
    document.body.innerHTML =
      '<a data-job-card href="#a">a</a><a data-job-card href="#b">b</a><a data-job-card href="#c">c</a>'
    Element.prototype.scrollIntoView = () => {}
    expect(moveCardFocus(1)?.textContent).toBe('a')
    expect(moveCardFocus(1)?.textContent).toBe('b')
    expect(moveCardFocus(-1)?.textContent).toBe('a')
    expect(moveCardFocus(-1)?.textContent).toBe('a')
    document.body.innerHTML = ''
  })
})

describe('listing on the card', () => {
  it('names the alert a Gmail job came from', () => {
    const xing = makeJob({ id: 1, source: 'gmail', listing: { provider: 'xing' } })
    expect(sourceOf(xing)).toEqual({ code: 'XNG', label: 'XING alert' })
    expect(sourceOf(makeJob({ id: 2, source: 'gmail' })).code).toBe('GML')
    expect(sourceOf(makeJob({ id: 3, source: 'arbeitsagentur' })).code).toBe('BA')
  })

  it('shows the place and the job type, never the salary', () => {
    const job = makeJob({
      id: 4,
      location: 'Erlangen',
      listing: { details: ['50.000 - 80.000 €/Jahr', 'For students'] },
    })
    expect(listingLine(job)).toBe('Erlangen · For students')
    expect(listingLine(makeJob({ id: 5, location: null }))).toBeNull()
  })
})

describe('filter decisions', () => {
  const fit = (verdict: 'in' | 'out', score: number | null) => ({
    verdict,
    by: score === null ? ('rules' as const) : ('claude' as const),
    score,
    job_type: 'full_time' as const,
    reason: 'Full-time role.',
    at: '2026-12-14T09:00:00Z',
  })

  it('puts only filter-skipped jobs in the Filtered out lane', () => {
    const filtered = makeJob({ id: 21, status: 'skipped', fit: fit('out', null) })
    const byHand = makeJob({ id: 22, status: 'skipped', fit: fit('in', 80) })
    const restored = makeJob({ id: 23, status: 'new', fit: fit('out', 20) })
    const groups = groupJobs([filtered, byHand, restored])
    expect(groups.filtered.map((j) => j.id)).toEqual([21])
    expect(groups.skipped.map((j) => j.id)).toEqual([22])
    expect(groups.new.map((j) => j.id)).toEqual([23])
    expect(isFilteredOut(restored)).toBe(false)
  })

  it('writes the fit line for a card', () => {
    expect(fitLine(makeJob({ id: 24, fit: fit('in', 82) }))).toEqual({
      text: 'Fit 82 · Full-time role.',
      tone: 'good',
    })
    expect(fitLine(makeJob({ id: 25, fit: fit('out', null) }))?.text).toBe(
      'Rules · Full-time role.',
    )
    expect(fitLine(makeJob({ id: 26 }))).toBeNull()
  })
})

describe('CV editor helpers', () => {
  const content = {
    role: 'AI Engineer',
    projects: [
      {
        kind: 'project',
        name: 'Speech Search',
        tech: 'Python',
        bullets: ['Built 3 indexes'],
        removed: false,
      },
      {
        kind: 'project',
        name: 'InterviewKit AI',
        tech: 'NLP',
        bullets: ['Ran 5 tests'],
        removed: false,
      },
    ],
    experiences: [
      {
        role: 'Intern',
        org: 'Speech Lab',
        dates: '',
        location: '',
        tech: 'PyTorch',
        bullets: ['Tuned 2 models'],
      },
    ],
    skills: [
      { label: 'Concepts', items: 'ML', locked: false },
      { label: 'Spoken Languages', items: 'English', locked: true },
    ],
  }

  it('lists editable fields like the backend and skips the locked skill line', () => {
    const keys = fieldTexts(content).map(([k]) => k)
    expect(keys).toEqual([
      'role',
      'project.0.name',
      'project.0.tech',
      'project.0.bullet.0',
      'project.1.name',
      'project.1.tech',
      'project.1.bullet.0',
      'experience.0.tech',
      'experience.0.bullet.0',
      'skill.0',
    ])
    expect(fieldLabel(content, 'project.1.bullet.0')).toBe('InterviewKit, bullet 1')
    expect(fieldLabel(content, 'project.0.name')).toBe('Speech, name')
    expect(fieldLabel(content, 'experience.0.tech')).toBe('Intern, Speech Lab, tech line')
  })

  it('sets one field and refuses the locked skill line', () => {
    const next = setField(content, 'experience.0.bullet.0', 'Trained 2 models')
    expect(next.experiences[0].bullets[0]).toBe('Trained 2 models')
    expect(content.experiences[0].bullets[0]).toBe('Tuned 2 models')
    expect(setField(content, 'skill.1', 'German')).toBe(content)
    expect(setField(content, 'project.1.name', 'X').projects[1].name).toBe('X')
  })

  it('diffs words', () => {
    expect(wordDiff('Built a fast index', 'Built a small fast index now')).toEqual([
      { op: 'equal', text: 'Built a' },
      { op: 'insert', text: 'small' },
      { op: 'equal', text: 'fast index' },
      { op: 'insert', text: 'now' },
    ])
    expect(plainText('Cut WER to **0.23**')).toBe('Cut WER to 0.23')
  })
})

describe('checkNowMessage', () => {
  const run = (started: boolean, running = started) => ({ started, running, skipped: null })

  it('reports both checks starting', () => {
    const m = checkNowMessage({ watchlist: run(true), alerts_started: true, alerts_error: null })
    expect(m.tone).toBe('success')
    expect(m.text).toMatch(/Gmail alerts and the watchlist/)
  })

  it('warns when n8n is not reachable', () => {
    const m = checkNowMessage({
      watchlist: run(true),
      alerts_started: false,
      alerts_error: 'n8n is not reachable. Start Docker Desktop (n8n runs in it).',
    })
    expect(m.tone).toBe('warning')
    expect(m.text).toContain('Start Docker Desktop')
  })

  it('mentions a watchlist run that is already going', () => {
    const m = checkNowMessage({
      watchlist: run(false, true),
      alerts_started: true,
      alerts_error: null,
    })
    expect(m.text).toMatch(/already going/)
  })

  it('is an error when nothing could start', () => {
    const m = checkNowMessage({ watchlist: run(false), alerts_started: false, alerts_error: 'x' })
    expect(m.tone).toBe('error')
  })
})
