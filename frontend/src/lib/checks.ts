/** What to tell the user after "Check now" (Gmail alerts through n8n, plus the watchlist). */

import type { CheckNowResult } from './types'

export interface CheckNowMessage {
  tone: 'success' | 'warning' | 'error'
  text: string
}

export function checkNowMessage(result: CheckNowResult): CheckNowMessage {
  const watchlist = result.watchlist.started || result.watchlist.running
  const alerts = result.alerts_started
  const gmailProblem = `Gmail alerts not checked: ${result.alerts_error ?? 'unknown error'}`
  if (alerts && result.watchlist.started) {
    return {
      tone: 'success',
      text: 'Checking Gmail alerts and the watchlist. New jobs appear on the board as they arrive.',
    }
  }
  if (alerts) {
    return {
      tone: 'success',
      text: 'Checking Gmail alerts. A watchlist run is already going; its jobs appear when it ends.',
    }
  }
  if (watchlist) {
    return {
      tone: 'warning',
      text: `${result.watchlist.started ? 'Checking the watchlist.' : 'A watchlist run is already going.'} ${gmailProblem}`,
    }
  }
  return { tone: 'error', text: `Nothing started. ${gmailProblem}` }
}
