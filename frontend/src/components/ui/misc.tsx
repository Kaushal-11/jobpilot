import { CircleAlert, Inbox } from 'lucide-react'
import type { ComponentProps, ReactNode } from 'react'
import { cn } from '../../lib/utils'
import { Button } from './button'

export function Badge({
  className,
  tone = 'neutral',
  ...props
}: ComponentProps<'span'> & { tone?: 'neutral' | 'accent' | 'warn' | 'cue' | 'danger' | 'info' }) {
  const tones = {
    neutral: 'border-ink-700 bg-ink-850 text-ink-300',
    accent: 'border-accent/30 bg-accent/10 text-accent',
    warn: 'border-amber-400/30 bg-amber-400/10 text-amber-300',
    cue: 'border-cue-400/30 bg-cue-400/10 text-cue-300',
    danger: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
    info: 'border-sky-400/30 bg-sky-400/10 text-sky-300',
  }
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[10px] leading-none tracking-wide',
        tones[tone],
        className,
      )}
      {...props}
    />
  )
}

export function Panel({ className, ...props }: ComponentProps<'section'>) {
  return (
    <section
      className={cn('rounded-xl border border-ink-800 bg-ink-900/60 p-5', className)}
      {...props}
    />
  )
}

export function PanelTitle({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3">
      <h2 className="legend !text-ink-400">{children}</h2>
      {aside}
    </div>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn('animate-pulse rounded-lg bg-ink-800/70', className)} />
}

export function EmptyState({
  title,
  children,
  icon = <Inbox aria-hidden />,
}: {
  title: string
  children?: ReactNode
  icon?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-ink-800 px-6 py-10 text-center [&_svg]:size-5 [&_svg]:text-ink-500">
      {icon}
      <p className="text-sm text-ink-200">{title}</p>
      {children && <div className="max-w-sm text-sm text-ink-500">{children}</div>}
    </div>
  )
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-3 rounded-xl border border-rose-500/30 bg-rose-500/5 p-4 text-sm"
    >
      <CircleAlert className="mt-0.5 size-4 shrink-0 text-rose-400" aria-hidden />
      <div className="flex-1 text-rose-200">{message}</div>
      {onRetry && (
        <Button size="sm" variant="ghost" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  )
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="rounded border border-ink-700 bg-ink-850 px-1.5 py-0.5 font-mono text-[11px] text-ink-300">
      {children}
    </kbd>
  )
}

export function Textarea({ className, ...props }: ComponentProps<'textarea'>) {
  return (
    <textarea
      className={cn(
        'w-full resize-y rounded-lg border border-ink-700 bg-ink-950/60 px-3 py-2 text-sm text-ink-100 placeholder:text-ink-500 focus-visible:border-accent/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/25',
        className,
      )}
      {...props}
    />
  )
}

export function Input({ className, ...props }: ComponentProps<'input'>) {
  return (
    <input
      className={cn(
        'h-9 w-full rounded-lg border border-ink-700 bg-ink-950/60 px-3 text-sm text-ink-100 placeholder:text-ink-500 focus-visible:border-accent/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/25',
        className,
      )}
      {...props}
    />
  )
}
