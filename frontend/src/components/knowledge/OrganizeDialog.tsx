import { useMutation } from '@tanstack/react-query'
import { Check, Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { errorMessage } from '../../hooks/useJobs'
import { api } from '../../lib/api'
import { pointsToText } from '../../lib/knowledge'
import type { OrganizeKind } from '../../lib/types'
import { cn } from '../../lib/utils'
import { Button } from '../ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog'
import { ErrorState, Skeleton, Textarea } from '../ui/misc'

/** "Organize with Claude": Claude splits the text into one-fact points and lists its
 *  tools; the user reviews and edits the result before it replaces the description.
 *  Nothing is saved until the page's Save. */
export function OrganizeDialog({
  open,
  onOpenChange,
  text,
  kind,
  title,
  tools,
  onApply,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  text: string
  kind: OrganizeKind
  title: string
  tools: string[]
  onApply: (text: string, tools: string[]) => void
}) {
  const [result, setResult] = useState('')
  const [picked, setPicked] = useState<string[]>([])
  const run = useMutation({
    mutationFn: () => api.organize(text, kind, title),
    onSuccess: (out) => {
      setResult(pointsToText(out.points))
      const known = new Set(tools.map((t) => t.toLowerCase()))
      setPicked(out.tools.filter((t) => !known.has(t.toLowerCase())))
    },
  })
  const { mutate, reset } = run

  useEffect(() => {
    if (open) mutate()
    else reset()
  }, [open, mutate, reset])

  const newTools = run.data
    ? run.data.tools.filter((t) => !tools.some((x) => x.toLowerCase() === t.toLowerCase()))
    : []
  const toggle = (tool: string) =>
    setPicked((p) => (p.includes(tool) ? p.filter((t) => t !== tool) : [...p, tool]))

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="space-y-4 p-5">
        <div>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="size-4 text-accent" aria-hidden /> Organize with Claude
          </DialogTitle>
          <DialogDescription>
            One fact per point, nothing added: every number must already be in your text. Edit the
            result if you like, then use it. It is saved with the page's Save.
          </DialogDescription>
        </div>

        {run.isPending && (
          <div className="space-y-2" aria-label="Organizing">
            <Skeleton className="h-5 w-3/4" />
            <Skeleton className="h-5 w-2/3" />
            <Skeleton className="h-5 w-4/5" />
          </div>
        )}
        {run.isError && (
          <ErrorState message={errorMessage(run.error)} onRetry={() => run.mutate()} />
        )}
        {run.isSuccess && (
          <>
            <Textarea
              aria-label="Organized points"
              rows={Math.min(14, result.split('\n').length + 1)}
              value={result}
              onChange={(e) => setResult(e.target.value)}
            />
            {newTools.length > 0 && (
              <div>
                <p className="text-xs text-ink-400">Tools it found that are not listed yet:</p>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {newTools.map((tool) => {
                    const on = picked.includes(tool)
                    return (
                      <button
                        key={tool}
                        type="button"
                        aria-pressed={on}
                        onClick={() => toggle(tool)}
                        className={cn(
                          'inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs transition-colors',
                          on
                            ? 'border-accent/60 bg-accent/15 text-ink-50'
                            : 'border-ink-700 text-ink-400 line-through',
                        )}
                      >
                        {on && <Check className="size-3" aria-hidden />} {tool}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}
          </>
        )}

        <div className="flex justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={!run.isSuccess || !result.trim()}
            onClick={() => {
              onApply(result.trim(), picked)
              onOpenChange(false)
            }}
          >
            Use this
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
