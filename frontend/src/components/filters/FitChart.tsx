import { useState } from 'react'
import { fitBins } from '../../lib/filters'
import { cn } from '../../lib/utils'

const W = 1000
const H = 150
const PAD_BOTTOM = 20
const GAP = 4

/** Claude's fit scores on the board as a histogram, with the threshold drawn in.
 *  Bars at or above the threshold are kept (accent); below it they are filtered (muted). */
export function FitChart({ scores, threshold }: { scores: number[]; threshold: number }) {
  const [hover, setHover] = useState<number | null>(null)
  const bins = fitBins(scores)
  const max = Math.max(1, ...bins.map((b) => b.count))
  const slot = W / bins.length
  const plotH = H - PAD_BOTTOM
  const kept = scores.filter((s) => s >= threshold).length
  const x = (threshold / 100) * W

  if (scores.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-ink-800 px-3 py-4 text-center text-xs text-ink-500">
        No fit scores yet. Run the filter and the scores of your jobs show up here.
      </p>
    )
  }

  const active = hover === null ? null : bins[hover]
  return (
    <figure className="relative">
      <figcaption className="mb-2 flex flex-wrap items-baseline justify-between gap-2 text-xs text-ink-400">
        <span>
          At <span className="font-mono text-ink-100">{threshold}</span>,{' '}
          <span className="font-medium text-ink-100">{kept}</span> of {scores.length} scored jobs
          pass
        </span>
        <span className="font-mono text-[10px] text-ink-500">
          {active
            ? `Fit ${active.from}-${active.to}: ${active.count} job${active.count === 1 ? '' : 's'}`
            : 'Hover a bar'}
        </span>
      </figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="h-auto w-full overflow-visible"
        role="img"
        aria-label={`Fit scores of ${scores.length} jobs; ${kept} at or above ${threshold}.`}
      >
        <line x1={0} x2={W} y1={plotH} y2={plotH} className="stroke-ink-800" strokeWidth={1} />
        {bins.map((b, i) => {
          const h = b.count ? Math.max(3, (b.count / max) * (plotH - 6)) : 0
          const left = i * slot + GAP / 2
          const width = slot - GAP
          const pass = b.from >= threshold
          return (
            <g key={b.from}>
              {h > 0 && (
                <path
                  d={`M${left},${plotH} v${-(h - 4)} q0,-4 4,-4 h${width - 8} q4,0 4,4 v${h - 4} z`}
                  className={cn(
                    'transition-colors',
                    pass ? 'fill-accent' : 'fill-ink-600',
                    hover === i && 'opacity-80',
                  )}
                />
              )}
              <rect
                x={i * slot}
                y={0}
                width={slot}
                height={plotH}
                fill="transparent"
                onMouseEnter={() => setHover(i)}
                onMouseLeave={() => setHover(null)}
              >
                <title>{`Fit ${b.from}-${b.to}: ${b.count} job${b.count === 1 ? '' : 's'}`}</title>
              </rect>
            </g>
          )
        })}
        <line
          x1={x}
          x2={x}
          y1={0}
          y2={plotH + 4}
          className="stroke-ink-100"
          strokeWidth={2}
          strokeDasharray="5 4"
        />
        {[0, 50, 100].map((v) => (
          <text
            key={v}
            x={(v / 100) * W}
            y={H - 2}
            textAnchor={v === 0 ? 'start' : v === 100 ? 'end' : 'middle'}
            className="fill-ink-500 font-mono text-[13px]"
          >
            {v}
          </text>
        ))}
      </svg>
    </figure>
  )
}
