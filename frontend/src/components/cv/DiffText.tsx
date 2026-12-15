import type { DiffChunk } from '../../lib/types'

/** Word diff chunks inline: insertions in the accent colour, deletions struck through. */
export function DiffText({ chunks }: { chunks: DiffChunk[] }) {
  return (
    <p className="text-sm leading-relaxed text-ink-300">
      {chunks.map((c, i) =>
        c.op === 'equal' ? (
          <span key={i}>{c.text} </span>
        ) : c.op === 'insert' ? (
          <ins key={i} className="rounded bg-accent/15 px-0.5 text-accent no-underline">
            {c.text}{' '}
          </ins>
        ) : (
          <del key={i} className="rounded bg-rose-500/10 px-0.5 text-rose-300/80">
            {c.text}{' '}
          </del>
        ),
      )}
    </p>
  )
}
