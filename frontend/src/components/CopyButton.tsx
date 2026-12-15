import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from './ui/button'

export function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      toast.error('Could not copy. Select the text and copy it yourself.')
    }
  }
  return (
    <Button size="sm" variant="ghost" onClick={() => void copy()} aria-live="polite">
      {copied ? <Check aria-hidden className="text-accent" /> : <Copy aria-hidden />}
      {copied ? 'Copied' : label}
    </Button>
  )
}
