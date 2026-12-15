import { BadgeCheck, ExternalLink, Mail, UserRound } from 'lucide-react'
import { errorMessage, useContacts } from '../../hooks/useJobs'
import type { Job } from '../../lib/types'
import { Badge, EmptyState, ErrorState, Skeleton } from '../ui/misc'

export function ContactsView({ job }: { job: Job }) {
  const contacts = useContacts(job.id)
  const report = job.contacts_report
  if (contacts.isPending) return <Skeleton className="h-40" />
  if (contacts.isError) {
    return (
      <ErrorState message={errorMessage(contacts.error)} onRetry={() => void contacts.refetch()} />
    )
  }
  return (
    <div className="space-y-4">
      {report && (
        <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-ink-400">
          <span>
            Domain:{' '}
            {report.domain ? (
              <a
                href={report.domain_source_url ?? undefined}
                target="_blank"
                rel="noreferrer"
                className="text-ink-200 hover:text-accent"
              >
                {report.domain}
              </a>
            ) : (
              'not found'
            )}
          </span>
          <span>
            Hunter: <span className="text-ink-200">{report.hunter.status}</span>
            {report.hunter.message && ` · ${report.hunter.message}`}
            {report.hunter.searches_left != null &&
              ` · ${report.hunter.searches_left} searches left`}
          </span>
        </div>
      )}
      {contacts.data.length === 0 ? (
        <EmptyState title="No contacts yet">Contacts are found after tailoring.</EmptyState>
      ) : (
        <ul className="grid gap-3 md:grid-cols-2">
          {contacts.data.map((c) => (
            <li key={c.id} className="rounded-xl border border-ink-800 bg-ink-900/60 p-4">
              <div className="flex items-start gap-3">
                <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-ink-800 text-ink-300">
                  {c.kind === 'hr_email' ? (
                    <Mail className="size-4" aria-hidden />
                  ) : (
                    <UserRound className="size-4" aria-hidden />
                  )}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="flex items-center gap-2 text-sm font-medium text-ink-50">
                    {c.name ?? 'Unknown name'}
                    {c.kind === 'hr_email' &&
                      (c.verified ? (
                        <Badge tone="accent">
                          <BadgeCheck className="size-3" aria-hidden /> verified
                        </Badge>
                      ) : (
                        <Badge tone="warn">from JD</Badge>
                      ))}
                  </p>
                  {c.title && <p className="text-xs text-ink-400">{c.title}</p>}
                  {c.reason && <p className="mt-1.5 text-sm text-ink-300">{c.reason}</p>}
                  <div className="mt-2 flex flex-wrap gap-3 text-xs">
                    {c.email && (
                      <span className="font-mono text-ink-200 select-all">{c.email}</span>
                    )}
                    {c.linkedin_url && (
                      <a
                        href={c.linkedin_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-accent hover:underline"
                      >
                        LinkedIn <ExternalLink className="size-3" aria-hidden />
                      </a>
                    )}
                    {c.source_url && (
                      <a
                        href={c.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-ink-400 hover:text-ink-100"
                      >
                        Source <ExternalLink className="size-3" aria-hidden />
                      </a>
                    )}
                  </div>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
