import { useHealth } from '../hooks/useHealth'

type Tone = 'pending' | 'ok' | 'warn' | 'error'

const dotClass: Record<Tone, string> = {
  pending: 'bg-ink-500 animate-pulse',
  ok: 'bg-accent shadow-[0_0_12px] shadow-accent/70',
  warn: 'bg-amber-400',
  error: 'bg-rose-500',
}

export function ApiStatus() {
  const { data, error, isPending, isFetching, refetch } = useHealth()

  let tone: Tone
  let label: string
  if (isPending) {
    tone = 'pending'
    label = 'Connecting to API…'
  } else if (error) {
    tone = 'error'
    label = 'API unreachable'
  } else if (data.status === 'ok') {
    tone = 'ok'
    label = 'API connected'
  } else {
    tone = 'warn'
    label = 'API degraded: database error'
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className="inline-flex items-center gap-3 rounded-full border border-ink-700 bg-ink-900/80 py-2 pr-2 pl-4 text-sm"
    >
      <span aria-hidden className={`size-2 rounded-full ${dotClass[tone]}`} />
      <span className="text-ink-100">{label}</span>
      {data && !error && <span className="font-mono text-xs text-ink-400">v{data.version}</span>}
      {error && (
        <button
          type="button"
          onClick={() => void refetch()}
          disabled={isFetching}
          className="rounded-full bg-ink-800 px-3 py-1 text-xs text-ink-100 transition-colors hover:bg-ink-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50"
        >
          {isFetching ? 'Retrying…' : 'Retry'}
        </button>
      )}
      {!error && <span className="w-2" />}
    </div>
  )
}
