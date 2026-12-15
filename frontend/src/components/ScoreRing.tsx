import { cn } from '../lib/utils'

/** Match score as a small ring. Colour follows the score; no score shows a dash. */
export function ScoreRing({ score, size = 36 }: { score: number | null; size?: number }) {
  const r = 15
  const c = 2 * Math.PI * r
  const tone =
    score === null
      ? 'text-ink-600'
      : score >= 70
        ? 'text-accent'
        : score >= 45
          ? 'text-ink-200'
          : 'text-rose-400'
  return (
    <div
      className={cn('relative grid shrink-0 place-items-center', tone)}
      style={{ width: size, height: size }}
      role="img"
      aria-label={score === null ? 'No match score yet' : `Match score ${score} of 100`}
    >
      <svg viewBox="0 0 36 36" className="absolute inset-0 -rotate-90">
        <circle
          cx="18"
          cy="18"
          r={r}
          fill="none"
          stroke="currentColor"
          strokeOpacity={0.15}
          strokeWidth={3}
        />
        {score !== null && (
          <circle
            cx="18"
            cy="18"
            r={r}
            fill="none"
            stroke="currentColor"
            strokeWidth={3}
            strokeLinecap="round"
            strokeDasharray={`${(score / 100) * c} ${c}`}
          />
        )}
      </svg>
      <span className="font-mono text-[11px] font-semibold text-ink-100">{score ?? '–'}</span>
    </div>
  )
}
