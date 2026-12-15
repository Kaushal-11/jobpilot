/** Test helpers: a fake API (routes by method + path), a fake EventSource and a router. */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { vi } from 'vitest'
import type { Job, JobEvent } from '../lib/types'
import { routes } from '../routes'

export type Handler = (body: unknown, url: URL) => unknown

export interface FakeApi {
  calls: { method: string; path: string; body: unknown }[]
  on: (method: string, path: string, handler: unknown) => void
}

export function json(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

export class HttpError {
  readonly status: number
  readonly detail: string

  constructor(status: number, detail: string) {
    this.status = status
    this.detail = detail
  }
}

/** Unknown routes answer 404, so a test shows which request it forgot to fake. */
export function fakeApi(): FakeApi {
  const handlers = new Map<string, Handler>()
  const calls: FakeApi['calls'] = []
  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, 'http://localhost')
    const method = (init?.method ?? 'GET').toUpperCase()
    const path = url.pathname.replace(/^\/api/, '')
    const body = init?.body ? (JSON.parse(String(init.body)) as unknown) : undefined
    calls.push({ method, path, body })
    const handler = handlers.get(`${method} ${path}`)
    if (!handler) return json({ detail: `No fake for ${method} ${path}` }, 404)
    const result = handler(body, url)
    if (result instanceof HttpError) return json({ detail: result.detail }, result.status)
    return result === undefined ? json(null, 204) : json(result)
  })
  vi.stubGlobal('fetch', fetchMock)
  return {
    calls,
    on: (method, path, handler) =>
      handlers.set(
        `${method} ${path}`,
        typeof handler === 'function' ? (handler as Handler) : () => handler,
      ),
  }
}

export class FakeEventSource {
  static instances: FakeEventSource[] = []
  static readonly CLOSED = 2
  readonly url: string
  readyState = 0
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  private listeners = new Map<string, ((e: MessageEvent<string>) => void)[]>()

  constructor(url: string) {
    this.url = url
    FakeEventSource.instances.push(this)
  }
  addEventListener(type: string, fn: (e: MessageEvent<string>) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn])
  }
  removeEventListener(type: string, fn: (e: MessageEvent<string>) => void) {
    this.listeners.set(
      type,
      (this.listeners.get(type) ?? []).filter((f) => f !== fn),
    )
  }
  close() {
    this.readyState = FakeEventSource.CLOSED
  }
  open() {
    this.readyState = 1
    this.onopen?.()
  }
  emit(event: JobEvent) {
    const message = new MessageEvent('job_event', { data: JSON.stringify(event) })
    for (const fn of this.listeners.get('job_event') ?? []) fn(message)
  }
}

export function stubEventSource(): typeof FakeEventSource {
  FakeEventSource.instances = []
  vi.stubGlobal('EventSource', FakeEventSource)
  return FakeEventSource
}

export function renderRoute(path: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const utils = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { ...utils, router, client }
}

/** Health and the board list, so each test only fakes what it is about. */
export function baseApi(jobs: Job[] = []): FakeApi {
  const api = fakeApi()
  api.on('GET', '/health', { status: 'ok', version: '0.1.0', db: 'ok' })
  api.on('GET', '/jobs', jobs)
  return api
}

let nextId = 100
export function makeJob(patch: Partial<Job> = {}): Job {
  const id = patch.id ?? nextId++
  return {
    id,
    url: `https://careers.lumora-audio.example/jobs/${id}`,
    jd_text: null,
    company: 'Lumora Audio GmbH',
    role: 'Machine Learning Engineer, Speech',
    location: 'Munich',
    language: 'en',
    cover_letter_required: false,
    match_score: 77,
    jd_extract: null,
    gap_report: null,
    tailor_report: null,
    cover_letter: null,
    contacts_report: null,
    source: 'link',
    status: 'new',
    error_message: null,
    output_dir: null,
    created_at: '2026-12-14T10:00:00Z',
    updated_at: '2026-12-14T10:00:00Z',
    ...patch,
  }
}

export function makeEvent(patch: Partial<JobEvent> & { job_id: number }): JobEvent {
  return {
    id: 1,
    from_status: 'new',
    to_status: 'fetching',
    step: 'intake',
    message: null,
    created_at: '2026-12-14T10:01:00Z',
    ...patch,
  }
}
