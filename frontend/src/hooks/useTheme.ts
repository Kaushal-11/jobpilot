import { useCallback, useEffect, useState } from 'react'

export type Theme = 'dark' | 'light'
export const THEME_KEY = 'jobpilot-theme'

function systemTheme(): Theme {
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

export function initialTheme(): Theme {
  try {
    const saved = window.localStorage.getItem(THEME_KEY)
    if (saved === 'light' || saved === 'dark') return saved
  } catch {
    // Storage blocked: follow the system.
  }
  return systemTheme()
}

/** The colour theme: saved choice, else the system's. Sets `data-theme` on <html>. */
export function useTheme(): { theme: Theme; toggle: () => void } {
  const [theme, setTheme] = useState<Theme>(initialTheme)
  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])
  const toggle = useCallback(() => {
    setTheme((t) => {
      const next = t === 'dark' ? 'light' : 'dark'
      try {
        window.localStorage.setItem(THEME_KEY, next)
      } catch {
        // Not saved; it still applies until reload.
      }
      return next
    })
  }, [])
  return { theme, toggle }
}
