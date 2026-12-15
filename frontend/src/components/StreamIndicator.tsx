import type { StreamState } from '../hooks/useLiveUpdates'
import { cn } from '../lib/utils'

const LABEL: Record<StreamState, string> = {
  connecting: 'Connecting',
  live: 'Live',
  offline: 'Offline',
}

export function StreamIndicator({ state }: { state: StreamState }) {
  return (
    <span
      role="status"
      aria-live="polite"
      title={state === 'live' ? 'Live updates from the agent' : 'Live updates are not connected'}
      className="inline-flex items-center gap-2 font-mono text-[11px] tracking-wider text-ink-400 uppercase"
    >
      <span
        aria-hidden
        className={cn(
          'size-1.5 rounded-full',
          state === 'live' && 'bg-accent shadow-[0_0_10px] shadow-accent/80',
          state === 'connecting' && 'animate-pulse bg-amber-400',
          state === 'offline' && 'bg-rose-500',
        )}
      />
      <span className="max-sm:sr-only">{LABEL[state]}</span>
    </span>
  )
}
