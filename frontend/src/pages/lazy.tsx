import { lazy, Suspense } from 'react'
import { Skeleton } from '../components/ui/misc'

// The heavier pages load as their own chunks. Suspense keeps the shell on screen meanwhile.
const JobPageChunk = lazy(() => import('./JobPage').then((m) => ({ default: m.JobPage })))
const WatchlistPageChunk = lazy(() =>
  import('./WatchlistPage').then((m) => ({ default: m.WatchlistPage })),
)
const FiltersPageChunk = lazy(() =>
  import('./FiltersPage').then((m) => ({ default: m.FiltersPage })),
)
const KnowledgePageChunk = lazy(() =>
  import('./KnowledgePage').then((m) => ({ default: m.KnowledgePage })),
)
const PrioritiesPageChunk = lazy(() =>
  import('./PrioritiesPage').then((m) => ({ default: m.PrioritiesPage })),
)
const CvEditorPageChunk = lazy(() =>
  import('./CvEditorPage').then((m) => ({ default: m.CvEditorPage })),
)

function PageSkeleton() {
  return (
    <div className="space-y-6" aria-busy>
      <Skeleton className="h-20 w-2/3" />
      <Skeleton className="h-96" />
    </div>
  )
}

export function LazyJobPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <JobPageChunk />
    </Suspense>
  )
}

export function LazyWatchlistPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <WatchlistPageChunk />
    </Suspense>
  )
}

export function LazyFiltersPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <FiltersPageChunk />
    </Suspense>
  )
}

export function LazyKnowledgePage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <KnowledgePageChunk />
    </Suspense>
  )
}

export function LazyPrioritiesPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <PrioritiesPageChunk />
    </Suspense>
  )
}

export function LazyCvEditorPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <CvEditorPageChunk />
    </Suspense>
  )
}
