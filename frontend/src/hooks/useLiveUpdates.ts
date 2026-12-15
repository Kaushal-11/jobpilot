import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { STATUS_LABEL } from '../lib/status'
import type { JobEvent, JobStatus } from '../lib/types'
import { keys } from './useJobs'

export type StreamState = 'connecting' | 'live' | 'offline'

const NOTIFY: ReadonlySet<JobStatus> = new Set(['needs_jd', 'needs_input', 'review', 'error'])

/**
 * One EventSource for the whole app. Each job event refreshes the queries it affects,
 * and statuses that need you raise a toast. EventSource reconnects by itself and
 * resumes with Last-Event-ID, so nothing is missed.
 */
export function useLiveUpdates(url = '/api/stream'): StreamState {
  const client = useQueryClient()
  const [state, setState] = useState<StreamState>(() =>
    typeof EventSource === 'undefined' ? 'offline' : 'connecting',
  )

  useEffect(() => {
    if (typeof EventSource === 'undefined') return
    const source = new EventSource(url)
    source.onopen = () => setState('live')
    source.onerror = () =>
      setState(source.readyState === EventSource.CLOSED ? 'offline' : 'connecting')
    const onEvent = (message: MessageEvent<string>) => {
      let event: JobEvent
      try {
        event = JSON.parse(message.data) as JobEvent
      } catch {
        return
      }
      void client.invalidateQueries({ queryKey: keys.jobs })
      void client.invalidateQueries({ queryKey: keys.job(event.job_id) })
      const changed = event.from_status !== event.to_status
      if (changed && NOTIFY.has(event.to_status)) {
        const notify = event.to_status === 'error' ? toast.error : toast.info
        notify(`Job #${event.job_id}: ${STATUS_LABEL[event.to_status]}`, {
          description: event.message ?? undefined,
        })
      }
    }
    source.addEventListener('job_event', onEvent as EventListener)
    return () => {
      source.removeEventListener('job_event', onEvent as EventListener)
      source.close()
    }
  }, [client, url])

  return state
}
