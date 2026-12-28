import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

type Block = { kind: 'heading' | 'text' | 'steps' | 'list'; lines: string[] }

const KINDS: [Block['kind'], RegExp][] = [
  ['heading', /^#{1,3}\s+/],
  ['steps', /^\d+[.)]\s+/],
  ['list', /^[-*]\s+/],
]

function toBlocks(text: string): Block[] {
  const blocks: Block[] = []
  let last: Block | null = null
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim()
    if (!line) { last = null; continue }
    const [kind, mark] = KINDS.find(([, m]) => m.test(line)) ?? ['text' as const, null]
    const content = mark ? line.replace(mark, '') : line
    if (last && last.kind === kind && kind !== 'heading') last.lines.push(content)
    else blocks.push(last = { kind, lines: [content] })
  }
  return blocks
}

/** **bold**, `code` and [links](/page). Anything else is shown as typed, never as HTML. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*.+?\*\*|`[^`]+`|\[[^\]]+\]\([^)\s]+\))/g).map((part, i) => {
    if (/^\*\*.+\*\*$/.test(part)) return <strong key={i} className="font-semibold text-gray-900">{part.slice(2, -2)}</strong>
    if (/^`[^`]+`$/.test(part)) return <code key={i} className="rounded bg-gray-100 px-1 py-0.5 text-[0.85em]">{part.slice(1, -1)}</code>
    const link = part.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/)
    if (!link) return part
    const [, label, to] = link
    const look = 'font-medium text-orange-700 underline underline-offset-2 hover:text-orange-800'
    if (/^\/(?![/\\])/.test(to)) return <Link key={i} to={to} className={look}>{label}</Link>
    if (/^https?:\/\//.test(to)) return <a key={i} href={to} target="_blank" rel="noreferrer" className={look}>{label}</a>
    return label
  })
}

/** A help guide's text. HR writes these, so the layout marks are few and simple. */
export function GuideText({ text }: { text: string }) {
  return (
    <div className="space-y-4 text-[15px] leading-relaxed text-gray-700">
      {toBlocks(text).map((b, i) => {
        if (b.kind === 'heading') return <h2 key={i} className="pt-2 text-base font-semibold text-gray-900">{inline(b.lines[0])}</h2>
        if (b.kind === 'steps') return <ol key={i} className="list-decimal space-y-2 pl-6 marker:font-semibold marker:text-orange-700">{b.lines.map((l, j) => <li key={j} className="pl-1">{inline(l)}</li>)}</ol>
        if (b.kind === 'list') return <ul key={i} className="list-disc space-y-1.5 pl-6 marker:text-gray-400">{b.lines.map((l, j) => <li key={j} className="pl-1">{inline(l)}</li>)}</ul>
        return <p key={i} className="whitespace-pre-line">{b.lines.map((l, j) => <span key={j}>{j > 0 && '\n'}{inline(l)}</span>)}</p>
      })}
    </div>
  )
}
