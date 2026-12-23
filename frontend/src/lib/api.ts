/** Typed client for the JobPilot API. Requests go to `/api`, which Vite proxies to FastAPI. */

import type {
  BaSearchState,
  CheckNowResult,
  CvChatMessage,
  Facts,
  FactsState,
  OrganizeKind,
  Organized,
  CvCheckReport,
  CvContent,
  CvRewriteOption,
  CvState,
  CvVersion,
  FieldDiff,
  FilterConfig,
  FilterState,
  Answer,
  AtsKind,
  Contact,
  Draft,
  Job,
  JobEvent,
  JobStatus,
  RerunStep,
  RunStarted,
  WatchlistCompany,
  WatchlistRun,
  CompanyCheck,
} from './types'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function readDetail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    if (body && typeof body === 'object' && 'detail' in body) {
      const { detail } = body as { detail: unknown }
      if (typeof detail === 'string') return detail
      if (Array.isArray(detail)) {
        return detail.map((d: { msg?: string }) => d.msg ?? JSON.stringify(d)).join('; ')
      }
      return JSON.stringify(detail)
    }
  } catch {
    // Not JSON: fall through to the status text.
  }
  return response.statusText || `Request failed with status ${response.status}`
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { Accept: 'application/json', ...init?.headers },
  })
  if (!response.ok) {
    throw new ApiError(response.status, await readDetail(response))
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  return apiFetch<T>(path, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

export interface Health {
  status: 'ok' | 'degraded'
  version: string
  db: 'ok' | 'error'
}

export const getHealth = (): Promise<Health> => apiFetch<Health>('/health')

/** The id of the existing job in a "duplicate URL" error, if that is what this is. */
export function duplicateJobId(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null
  const match = /\(id (\d+)\)/.exec(error.message)
  return match ? Number(match[1]) : null
}

export const api = {
  facts: () => apiFetch<FactsState>('/facts'),
  saveFacts: (facts: Facts) => send<FactsState>('PUT', '/facts', { facts }),
  organize: (text: string, kind: OrganizeKind, title: string) =>
    send<Organized>('POST', '/facts/organize', { text, kind, title }),
  jobs: () => apiFetch<Job[]>('/jobs?limit=500'),
  job: (id: number) => apiFetch<Job>(`/jobs/${id}`),
  events: (id: number) => apiFetch<JobEvent[]>(`/jobs/${id}/events`),
  answers: (id: number) => apiFetch<Answer[]>(`/jobs/${id}/answers`),
  contacts: (id: number) => apiFetch<Contact[]>(`/jobs/${id}/contacts`),
  drafts: (id: number) => apiFetch<Draft[]>(`/jobs/${id}/drafts`),
  files: (id: number) => apiFetch<string[]>(`/jobs/${id}/files`),

  createJob: (input: { url: string } | { jd_text: string }) => send<Job>('POST', '/jobs', input),
  updateJob: (id: number, patch: { cover_letter?: string; priority?: number | null }) =>
    send<Job>('PATCH', `/jobs/${id}`, patch),
  run: (id: number) => send<RunStarted>('POST', `/jobs/${id}/run`),
  pasteJd: (id: number, jdText: string) =>
    send<RunStarted>('POST', `/jobs/${id}/jd`, { jd_text: jdText }),
  continueRun: (id: number, note?: string) =>
    send<RunStarted>('POST', `/jobs/${id}/continue`, note ? { note } : {}),
  approve: (id: number) => send<RunStarted>('POST', `/jobs/${id}/approve`),
  rerun: (id: number, step: RerunStep) => send<RunStarted>('POST', `/jobs/${id}/rerun`, { step }),
  transition: (id: number, toStatus: JobStatus, message?: string) =>
    send<JobEvent>('POST', `/jobs/${id}/transition`, {
      to_status: toStatus,
      step: 'ui',
      message: message ?? null,
    }),
  answer: (answerId: number, text: string) =>
    send<Answer>('PATCH', `/answers/${answerId}`, { answer: text }),
  editDraft: (draftId: number, patch: Partial<Pick<Draft, 'subject' | 'body' | 'recipient'>>) =>
    send<Draft>('PATCH', `/drafts/${draftId}`, patch),
  gmailDraft: (draftId: number) => send<Draft>('POST', `/drafts/${draftId}/gmail`),

  watchlist: () => apiFetch<WatchlistCompany[]>('/watchlist'),
  addCompany: (input: { company: string; careers_url: string | null; ats: AtsKind }) =>
    send<WatchlistCompany>('POST', '/watchlist', { ...input, active: true }),
  watchlistRun: () => apiFetch<WatchlistRun>('/watchlist/run'),
  /** A person's check: runs even if today's scheduled check already ran. */
  checkWatchlist: (force = false) =>
    send<WatchlistRun>('POST', '/watchlist/check', { force, manual: true }),
  /** Gmail alerts (through n8n) and the watchlist, right now. */
  checkNow: () => send<CheckNowResult>('POST', '/checks/now'),
  discoverWatchlist: () => send<WatchlistRun>('POST', '/watchlist/discover'),
  checkCompany: (id: number) => send<CompanyCheck>('POST', `/watchlist/${id}/check`),
  discoverCompany: (id: number) => send<WatchlistCompany>('POST', `/watchlist/${id}/discover`),
  updateCompany: (id: number, patch: Partial<Pick<WatchlistCompany, 'active' | 'careers_url'>>) =>
    send<WatchlistCompany>('PATCH', `/watchlist/${id}`, patch),
  removeCompany: (id: number) => send<void>('DELETE', `/watchlist/${id}`),

  baSearch: () => apiFetch<BaSearchState>('/sources/arbeitsagentur'),
  runBaSearch: () => send<BaSearchState>('POST', '/sources/arbeitsagentur/search'),

  cv: (id: number) => apiFetch<CvState>(`/jobs/${id}/cv`),
  checkCv: (id: number, content: CvContent) =>
    send<CvCheckReport>('POST', `/jobs/${id}/cv/check`, content),
  saveCv: (
    id: number,
    content: CvContent,
    source: 'manual' | 'rewrite' | 'chat' = 'manual',
    note?: string,
  ) => send<CvState>('PUT', `/jobs/${id}/cv`, { content, source, note }),
  rewriteCv: (id: number, field: string, instruction: string, content: CvContent) =>
    send<{ field: string; options: CvRewriteOption[] }>('POST', `/jobs/${id}/cv/rewrite`, {
      field,
      instruction,
      content,
    }),
  cvChat: (id: number) => apiFetch<CvChatMessage[]>(`/jobs/${id}/cv/chat`),
  sendCvChat: (id: number, message: string, content: CvContent) =>
    send<CvChatMessage>('POST', `/jobs/${id}/cv/chat`, { message, content }),
  markCvEdit: (id: number, messageId: number, index: number, status: 'applied' | 'dismissed') =>
    send<CvChatMessage>('PATCH', `/jobs/${id}/cv/chat/${messageId}/edits/${index}`, { status }),
  clearCvChat: (id: number) => send<void>('DELETE', `/jobs/${id}/cv/chat`),
  cvVersions: (id: number) => apiFetch<CvVersion[]>(`/jobs/${id}/cv/versions`),
  cvVersionDiff: (id: number, n: number, against: 'previous' | 'master') =>
    apiFetch<FieldDiff[]>(`/jobs/${id}/cv/versions/${n}/diff?against=${against}`),
  restoreCv: (id: number, n: number) =>
    send<CvState>('POST', `/jobs/${id}/cv/versions/${n}/restore`),

  filter: () => apiFetch<FilterState>('/filter'),
  saveFilter: (config: FilterConfig) => send<FilterState>('PUT', '/filter/settings', config),
  runFilter: (refilter = false) => send<FilterState>('POST', '/filter/run', { refilter }),
}

export const fileUrl = (jobId: number, name: string): string =>
  `/api/jobs/${jobId}/files/${encodeURIComponent(name)}`
export const masterPdfUrl = (lang: 'en' | 'de'): string => `/api/cv/master.pdf?lang=${lang}`
