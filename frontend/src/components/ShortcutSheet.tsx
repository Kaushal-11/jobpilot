import { SHORTCUTS } from '../hooks/useShortcuts'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from './ui/dialog'
import { Kbd } from './ui/misc'

export function ShortcutSheet({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="p-5">
        <DialogTitle>Keyboard shortcuts</DialogTitle>
        <DialogDescription className="mt-1">
          Single keys work anywhere except while you type in a field.
        </DialogDescription>
        <dl className="mt-4 divide-y divide-ink-800">
          {SHORTCUTS.map(({ keys, what }) => (
            <div key={what} className="flex items-center justify-between gap-4 py-2 text-sm">
              <dt className="text-ink-300">{what}</dt>
              <dd className="flex shrink-0 items-center gap-1">
                {keys.map((key, i) => (
                  <span key={key} className="flex items-center gap-1">
                    {i > 0 && <span className="text-xs text-ink-600">then</span>}
                    <Kbd>{key}</Kbd>
                  </span>
                ))}
              </dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  )
}
