import { Link, type RouteObject } from 'react-router'
import { AppShell } from './components/AppShell'
import { EmptyState } from './components/ui/misc'
import { BoardPage } from './pages/BoardPage'
import {
  LazyCvEditorPage,
  LazyFiltersPage,
  LazyJobPage,
  LazyKnowledgePage,
  LazyPrioritiesPage,
  LazyWatchlistPage,
} from './pages/lazy'

export const routes: RouteObject[] = [
  {
    element: <AppShell />,
    children: [
      { index: true, element: <BoardPage /> },
      { path: 'jobs/:id', element: <LazyJobPage /> },
      { path: 'jobs/:id/cv', element: <LazyCvEditorPage /> },
      { path: 'watchlist', element: <LazyWatchlistPage /> },
      { path: 'filters', element: <LazyFiltersPage /> },
      { path: 'knowledge', element: <LazyKnowledgePage /> },
      { path: 'priorities', element: <LazyPrioritiesPage /> },
      {
        path: '*',
        element: (
          <EmptyState title="Page not found">
            <Link to="/" className="text-accent hover:underline">
              Back to the board
            </Link>
          </EmptyState>
        ),
      },
    ],
  },
]
