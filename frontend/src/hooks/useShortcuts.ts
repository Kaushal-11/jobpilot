import { useEffect, useRef } from 'react'

/** Global single-key shortcuts. They never fire while typing in a field or with a modifier. */

export const FOCUS_SEARCH_EVENT = 'jobpilot:focus-search'

export const SHORTCUTS: { keys: string[]; what: string }[] = [
  { keys: ['Ctrl K'], what: 'Paste a job link or JD, or jump to a job or company' },
  { keys: ['/'], what: 'Search the board' },
  { keys: ['J'], what: 'Next job card' },
  { keys: ['K'], what: 'Previous job card' },
  { keys: ['Enter'], what: 'Open the focused job' },
  { keys: ['S'], what: 'Skip the focused new job (undo from the toast)' },
  { keys: ['G', 'B'], what: 'Go to the board' },
  { keys: ['G', 'W'], what: 'Go to the watchlist' },
  { keys: ['G', 'F'], what: 'Go to the filter settings' },
  { keys: ['?'], what: 'Show these shortcuts' },
]

export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return (
    target.isContentEditable ||
    target.tagName === 'INPUT' ||
    target.tagName === 'TEXTAREA' ||
    target.tagName === 'SELECT'
  )
}

/** Moves focus to the next or previous job card in reading order. */
export function moveCardFocus(step: 1 | -1, root: ParentNode = document): HTMLElement | null {
  const cards = Array.from(root.querySelectorAll<HTMLElement>('[data-job-card]'))
  if (cards.length === 0) return null
  const current = cards.findIndex((card) => card === document.activeElement)
  const next =
    current === -1
      ? step === 1
        ? 0
        : cards.length - 1
      : Math.min(cards.length - 1, Math.max(0, current + step))
  cards[next].focus()
  cards[next].scrollIntoView({ block: 'nearest', inline: 'nearest' })
  return cards[next]
}

export function useShortcuts(actions: { navigate: (path: string) => void; openHelp: () => void }) {
  const ref = useRef(actions)
  useEffect(() => {
    ref.current = actions
  })

  useEffect(() => {
    let pendingG = 0
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return
      if (isTyping(event.target)) return
      if (document.querySelector('[role="dialog"]')) return
      const key = event.key.toLowerCase()

      if (pendingG && Date.now() - pendingG < 1200) {
        pendingG = 0
        if (key === 'b') ref.current.navigate('/')
        else if (key === 'w') ref.current.navigate('/watchlist')
        else if (key === 'f') ref.current.navigate('/filters')
        else return
        event.preventDefault()
        return
      }
      pendingG = 0

      if (event.key === '?') ref.current.openHelp()
      else if (key === 'g') pendingG = Date.now()
      else if (event.key === '/') window.dispatchEvent(new Event(FOCUS_SEARCH_EVENT))
      else if (key === 'j') moveCardFocus(1)
      else if (key === 'k') moveCardFocus(-1)
      else if (key === 's') {
        const card = document.activeElement?.closest('[data-card]')
        const skip = card?.querySelector<HTMLButtonElement>('[data-skip]')
        if (!skip) return
        skip.click()
      } else return
      event.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}
