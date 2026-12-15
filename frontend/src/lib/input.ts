/** What the command bar does with pasted text: a job link, a full JD, or neither. */

export const MIN_JD_CHARS = 50 // matches JdPaste in the backend

export type ParsedInput =
  | { kind: 'url'; url: string }
  | { kind: 'jd'; text: string }
  | { kind: 'empty' }
  | { kind: 'short'; text: string }

export function parseJobInput(raw: string): ParsedInput {
  const text = raw.trim()
  if (!text) return { kind: 'empty' }
  if (!/\s/.test(text) && /^https?:\/\//i.test(text)) {
    try {
      const url = new URL(text)
      if (url.hostname.includes('.')) return { kind: 'url', url: url.toString() }
    } catch {
      // Not a valid URL: treat as text below.
    }
  }
  return text.length >= MIN_JD_CHARS ? { kind: 'jd', text } : { kind: 'short', text }
}
