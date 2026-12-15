import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, ApiError } from '../lib/api'
import type { RerunStep } from '../lib/types'

export const keys = {
  jobs: ['jobs'] as const,
  job: (id: number) => ['job', id] as const,
  events: (id: number) => ['job', id, 'events'] as const,
  answers: (id: number) => ['job', id, 'answers'] as const,
  contacts: (id: number) => ['job', id, 'contacts'] as const,
  drafts: (id: number) => ['job', id, 'drafts'] as const,
  files: (id: number) => ['job', id, 'files'] as const,
  watchlist: ['watchlist'] as const,
}

export const useJobs = () => useQuery({ queryKey: keys.jobs, queryFn: api.jobs })
export const useJob = (id: number) =>
  useQuery({ queryKey: keys.job(id), queryFn: () => api.job(id) })
export const useEvents = (id: number) =>
  useQuery({ queryKey: keys.events(id), queryFn: () => api.events(id) })
export const useAnswers = (id: number) =>
  useQuery({ queryKey: keys.answers(id), queryFn: () => api.answers(id) })
export const useContacts = (id: number) =>
  useQuery({ queryKey: keys.contacts(id), queryFn: () => api.contacts(id) })
export const useDrafts = (id: number) =>
  useQuery({ queryKey: keys.drafts(id), queryFn: () => api.drafts(id) })
export const useFiles = (id: number) =>
  useQuery({ queryKey: keys.files(id), queryFn: () => api.files(id) })

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof TypeError) return 'The API is not reachable. Is the backend running?'
  return error instanceof Error ? error.message : String(error)
}

function useAction<A extends unknown[]>(
  id: number,
  fn: (...args: A) => Promise<unknown>,
  done: string,
) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (args: A) => fn(...args),
    onSuccess: () => {
      toast.success(done)
      void client.invalidateQueries({ queryKey: keys.job(id) })
      void client.invalidateQueries({ queryKey: keys.jobs })
    },
    onError: (error) => toast.error(errorMessage(error)),
  })
}

/** Agent actions on one job. Every action refreshes the job and its timeline. */
export function useJobActions(id: number) {
  return {
    run: useAction(id, () => api.run(id), 'Agent started.'),
    pasteJd: useAction(
      id,
      (text: string) => api.pasteJd(id, text),
      'JD saved. The agent continues.',
    ),
    continueRun: useAction(id, (note?: string) => api.continueRun(id, note), 'Tailoring started.'),
    approve: useAction(id, () => api.approve(id), 'Approved. Nothing was sent.'),
    rerun: useAction(id, (step: RerunStep) => api.rerun(id, step), 'Rerun started.'),
    skip: useAction(
      id,
      () => api.transition(id, 'skipped', 'Skipped from the UI.'),
      'Job skipped.',
    ),
    restore: useAction(
      id,
      () => api.transition(id, 'new', 'Restored from the UI.'),
      'Job restored.',
    ),
  }
}
