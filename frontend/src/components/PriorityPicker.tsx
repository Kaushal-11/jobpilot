import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Flag } from 'lucide-react'
import { toast } from 'sonner'
import { errorMessage, keys } from '../hooks/useJobs'
import { api } from '../lib/api'
import type { Job } from '../lib/types'
import { cn } from '../lib/utils'

const LEVELS = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]

/** Your own 1-10 rating for a job. Saved at once; empty clears it. */
export function PriorityPicker({ job, className }: { job: Job; className?: string }) {
  const client = useQueryClient()
  const save = useMutation({
    mutationFn: (priority: number | null) => api.updateJob(job.id, { priority }),
    onSuccess: (updated) => {
      client.setQueryData<Job>(keys.job(job.id), (old) => (old ? { ...old, ...updated } : old))
      client.setQueryData<Job[]>(keys.jobs, (jobs) =>
        jobs?.map((j) => (j.id === updated.id ? { ...j, priority: updated.priority } : j)),
      )
      void client.invalidateQueries({ queryKey: keys.job(job.id) })
      void client.invalidateQueries({ queryKey: keys.jobs })
    },
    onError: (error) => toast.error(errorMessage(error)),
  })
  const value = save.isPending ? save.variables : job.priority
  const rated = value != null

  return (
    <label
      className={cn(
        'relative inline-flex h-7 items-center gap-1 rounded-md border pr-1 pl-2 text-xs focus-within:ring-2 focus-within:ring-accent/25',
        rated
          ? 'border-accent/40 bg-accent/10 text-accent'
          : 'border-ink-800 bg-ink-900/70 text-ink-400',
        className,
      )}
    >
      <Flag className="size-3" aria-hidden />
      <select
        aria-label={`Priority for ${job.role ?? `job ${job.id}`}`}
        value={value ?? ''}
        disabled={save.isPending}
        onChange={(e) => save.mutate(e.target.value === '' ? null : Number(e.target.value))}
        className="cursor-pointer appearance-none bg-transparent pr-1 font-mono tabular-nums focus-visible:outline-none disabled:cursor-wait [&>option]:bg-ink-900 [&>option]:text-ink-100"
      >
        <option value="">None</option>
        {LEVELS.map((level) => (
          <option key={level} value={level}>
            {level}
          </option>
        ))}
      </select>
    </label>
  )
}
