import { useMutation, useQuery } from '@tanstack/react-query'
import { History, RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { errorMessage } from '../../hooks/useJobs'
import { api } from '../../lib/api'
import { CV_SOURCE_LABEL } from '../../lib/cvEditor'
import type { CvState } from '../../lib/types'
import { cn, timeAgo } from '../../lib/utils'
import { Button } from '../ui/button'
import { ConfirmDialog } from '../ui/confirm'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog'
import { Badge, EmptyState, ErrorState, Skeleton } from '../ui/misc'
import { DiffText } from './DiffText'

/** Every saved version, the word diff of one against the version before or the master,
 *  and restore (which saves the old text as a new version). */
export function VersionsDialog({
  jobId,
  open,
  onOpenChange,
  current,
  dirty,
  onRestored,
}: {
  jobId: number
  open: boolean
  onOpenChange: (open: boolean) => void
  current: number
  dirty: boolean
  onRestored: (state: CvState) => void
}) {
  const [selected, setSelected] = useState(current)
  const [against, setAgainst] = useState<'previous' | 'master'>('previous')
  const [confirming, setConfirming] = useState(false)
  const list = useQuery({
    queryKey: ['cv', jobId, 'versions', current],
    queryFn: () => api.cvVersions(jobId),
    enabled: open,
  })
  const diff = useQuery({
    queryKey: ['cv', jobId, 'diff', selected, against],
    queryFn: () => api.cvVersionDiff(jobId, selected, against),
    enabled: open,
  })
  const restore = useMutation({
    mutationFn: () => api.restoreCv(jobId, selected),
    onSuccess: (state) => {
      toast.success(`Restored v${selected} as v${state.version.number}.`)
      onRestored(state)
      onOpenChange(false)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="top-[6vh] w-[min(64rem,calc(100vw-2rem))]">
        <div className="border-b border-ink-800 px-5 py-4">
          <DialogTitle className="flex items-center gap-2">
            <History className="size-4 text-accent" aria-hidden /> CV versions
          </DialogTitle>
          <DialogDescription>
            Every save is kept. Restoring saves the old text as a new version.
          </DialogDescription>
        </div>
        <div className="grid max-h-[72vh] gap-0 sm:grid-cols-[16rem_1fr]">
          <ul className="overflow-y-auto border-b border-ink-800 p-2 sm:border-r sm:border-b-0">
            {list.isPending && <Skeleton className="h-24" />}
            {list.isError && <ErrorState message={errorMessage(list.error)} />}
            {list.data?.map((v) => (
              <li key={v.number}>
                <button
                  type="button"
                  aria-pressed={selected === v.number}
                  onClick={() => setSelected(v.number)}
                  className={cn(
                    'w-full rounded-lg px-3 py-2 text-left transition-colors focus-visible:outline-2 focus-visible:outline-accent',
                    selected === v.number ? 'bg-ink-800' : 'hover:bg-ink-850',
                  )}
                >
                  <span className="flex items-center gap-2">
                    <span className="font-mono text-sm text-ink-50">v{v.number}</span>
                    <Badge tone={v.source === 'agent' ? 'info' : 'neutral'}>
                      {CV_SOURCE_LABEL[v.source]}
                    </Badge>
                    {v.number === current && <Badge tone="accent">live</Badge>}
                    <Badge tone={v.passed ? 'neutral' : 'danger'} className="ml-auto">
                      {v.passed ? 'ok' : `${v.problems.length}`}
                    </Badge>
                  </span>
                  <span className="mt-0.5 block truncate text-xs text-ink-400">
                    {v.note ?? 'No note'} · {timeAgo(v.created_at)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div className="flex min-h-0 flex-col">
            <div className="flex flex-wrap items-center gap-2 border-b border-ink-800 px-4 py-2">
              <span className="text-sm text-ink-200">v{selected} against</span>
              {(['previous', 'master'] as const).map((a) => (
                <button
                  key={a}
                  type="button"
                  aria-pressed={against === a}
                  onClick={() => setAgainst(a)}
                  className={cn(
                    'rounded-md px-2 py-0.5 text-xs focus-visible:outline-2 focus-visible:outline-accent',
                    against === a ? 'bg-ink-800 text-ink-50' : 'text-ink-400 hover:text-ink-100',
                  )}
                >
                  {a === 'previous' ? 'the version before' : 'the master CV'}
                </button>
              ))}
              <Button
                size="sm"
                className="ml-auto"
                onClick={() => (dirty ? setConfirming(true) : restore.mutate())}
                disabled={selected === current}
                loading={restore.isPending}
              >
                <RotateCcw aria-hidden /> Restore v{selected}
              </Button>
            </div>
            <div className="overflow-y-auto p-4">
              {diff.isPending && <Skeleton className="h-32" />}
              {diff.isError && <ErrorState message={errorMessage(diff.error)} />}
              {diff.data?.length === 0 && <EmptyState title="No differences" />}
              <ul className="space-y-3">
                {diff.data?.map((d) => (
                  <li key={d.location} className="rounded-xl border border-ink-800 p-3">
                    <div className="mb-1 flex items-center gap-2">
                      <span className="font-mono text-[11px] text-ink-400">{d.location}</span>
                      <span className="ml-auto font-mono text-[11px] text-accent">
                        +{d.words_added}
                      </span>
                      <span className="font-mono text-[11px] text-rose-400">
                        −{d.words_removed}
                      </span>
                    </div>
                    <DiffText chunks={d.chunks} />
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
        <ConfirmDialog
          open={confirming}
          onOpenChange={setConfirming}
          title={`Restore v${selected}?`}
          description="Restoring drops your unsaved edits in the editor."
          confirmLabel="Restore"
          danger
          loading={restore.isPending}
          onConfirm={() => {
            setConfirming(false)
            restore.mutate()
          }}
        />
      </DialogContent>
    </Dialog>
  )
}
