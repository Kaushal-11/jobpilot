import {
  BookUser,
  Command as CommandIcon,
  Filter,
  Keyboard,
  LayoutGrid,
  ListOrdered,
  Moon,
  Radar,
  Sun,
} from 'lucide-react'
import { MotionConfig } from 'motion/react'
import { useEffect, useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router'
import { Toaster } from 'sonner'
import { useLiveUpdates } from '../hooks/useLiveUpdates'
import { useShortcuts } from '../hooks/useShortcuts'
import { useTheme } from '../hooks/useTheme'
import { cn } from '../lib/utils'
import { ApiStatus } from './ApiStatus'
import { CommandBar } from './CommandBar'
import { ShortcutSheet } from './ShortcutSheet'
import { StreamIndicator } from './StreamIndicator'
import { Kbd } from './ui/misc'

const navClass = ({ isActive }: { isActive: boolean }) =>
  cn(
    'inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-accent [&_svg]:size-4',
    isActive
      ? 'bg-ink-850 text-ink-50 shadow-[inset_0_-2px_0] shadow-accent'
      : 'text-ink-400 hover:text-ink-100',
  )

export function AppShell() {
  const [commandOpen, setCommandOpen] = useState(false)
  const [helpOpen, setHelpOpen] = useState(false)
  const stream = useLiveUpdates()
  const { theme, toggle: toggleTheme } = useTheme()
  const navigate = useNavigate()
  useShortcuts({ navigate: (path) => void navigate(path), openHelp: () => setHelpOpen(true) })

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setCommandOpen((open) => !open)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <MotionConfig reducedMotion="user">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-accent focus:px-3 focus:py-2 focus:text-ink-950"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-30 border-b border-ink-800/80 bg-ink-950/75 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-4 px-4 sm:px-6">
          <NavLink
            to="/"
            className="flex items-center gap-2.5 focus-visible:outline-2 focus-visible:outline-accent"
          >
            <Logo />
            <span className="font-display text-[16px] font-bold tracking-tight text-ink-50">
              Job<span className="text-accent">Pilot</span>
            </span>
          </NavLink>
          <nav aria-label="Main" className="ml-2 flex items-center gap-1">
            <NavLink to="/" end className={navClass}>
              <LayoutGrid aria-hidden />
              <span className="hidden sm:inline">Board</span>
            </NavLink>
            <NavLink to="/watchlist" className={navClass}>
              <Radar aria-hidden />
              <span className="hidden sm:inline">Watchlist</span>
            </NavLink>
            <NavLink to="/filters" className={navClass}>
              <Filter aria-hidden />
              <span className="hidden sm:inline">Filters</span>
            </NavLink>
            <NavLink to="/priorities" className={navClass}>
              <ListOrdered aria-hidden />
              <span className="hidden sm:inline">Priorities</span>
            </NavLink>
            <NavLink to="/knowledge" className={navClass}>
              <BookUser aria-hidden />
              <span className="hidden sm:inline">Knowledge</span>
            </NavLink>
          </nav>
          <div className="ml-auto flex items-center gap-3 sm:gap-4">
            <StreamIndicator state={stream} />
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={
                theme === 'dark' ? 'Switch to the light theme' : 'Switch to the dark theme'
              }
              title={theme === 'dark' ? 'Light theme' : 'Dark theme'}
              className="grid size-9 place-items-center rounded-lg text-ink-400 transition-colors hover:bg-ink-850 hover:text-ink-100 focus-visible:outline-2 focus-visible:outline-accent"
            >
              {theme === 'dark' ? (
                <Sun className="size-4" aria-hidden />
              ) : (
                <Moon className="size-4" aria-hidden />
              )}
            </button>
            <button
              type="button"
              onClick={() => setHelpOpen(true)}
              aria-label="Keyboard shortcuts"
              title="Keyboard shortcuts (?)"
              className="hidden size-9 place-items-center rounded-lg text-ink-400 transition-colors hover:bg-ink-850 hover:text-ink-100 focus-visible:outline-2 focus-visible:outline-accent sm:grid"
            >
              <Keyboard className="size-4" aria-hidden />
            </button>
            <button
              type="button"
              onClick={() => setCommandOpen(true)}
              className="group flex h-9 items-center gap-3 rounded-lg border border-ink-700 bg-ink-900 px-2.5 sm:pr-2 sm:pl-3 text-sm text-ink-400 transition-colors hover:border-ink-600 hover:text-ink-100 focus-visible:outline-2 focus-visible:outline-accent"
            >
              <CommandIcon className="size-4" aria-hidden />
              <span className="hidden md:inline">Paste a job link or JD</span>
              <span className="sr-only md:hidden">Add a job</span>
              <span className="hidden sm:inline-flex">
                <Kbd>Ctrl K</Kbd>
              </span>
            </button>
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-[1600px] px-4 pt-6 pb-16 sm:px-6">
        <Outlet context={{ openCommandBar: () => setCommandOpen(true) }} />
      </main>
      <footer className="mx-auto flex max-w-[1600px] justify-end px-4 pb-6 sm:px-6">
        <ApiStatus />
      </footer>
      <CommandBar open={commandOpen} onOpenChange={setCommandOpen} />
      <ShortcutSheet open={helpOpen} onOpenChange={setHelpOpen} />
      <Toaster
        theme={theme}
        position="bottom-left"
        toastOptions={{
          classNames: {
            toast: '!bg-ink-900 !border-ink-700 !text-ink-100 !font-sans',
            description: '!text-ink-400',
          },
        }}
      />
    </MotionConfig>
  )
}

/** An attitude indicator: the horizon tilted, the way a pilot sees a banking turn. */
function Logo() {
  return (
    <svg aria-hidden viewBox="0 0 28 28" className="size-7">
      <defs>
        <clipPath id="jp-logo">
          <circle cx="14" cy="14" r="12" />
        </clipPath>
      </defs>
      <circle cx="14" cy="14" r="13" className="fill-ink-900 stroke-ink-700" strokeWidth="1" />
      <g clipPath="url(#jp-logo)">
        <path d="M-2 17.5 L30 10.5 L30 30 L-2 30 Z" className="fill-accent" />
      </g>
      <path
        d="M7.5 14 h4 l2.5 2.5 l2.5 -2.5 h4"
        fill="none"
        className="stroke-ink-50"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}
