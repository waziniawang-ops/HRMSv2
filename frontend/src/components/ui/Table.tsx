import { cn } from '@/lib/utils'
import { useEffect, useRef, type ReactNode } from 'react'

/** Copies each column's heading onto its cells, for index.css to show on phones. */
function labelCells(table: HTMLTableElement) {
  const headings = [...(table.tHead?.rows[0]?.cells ?? [])].map(th => th.textContent?.trim() ?? '')
  for (const body of table.tBodies) {
    for (const row of body.rows) {
      // A row that opens with a wide cell holds details of the one above, not columns.
      const isDetail = row.cells[0]?.colSpan > 1
      let column = 0
      for (const cell of row.cells) {
        const label = isDetail || cell.colSpan > 1 ? '' : headings[column] ?? ''
        if (cell.dataset.label !== label) cell.dataset.label = label
        column += cell.colSpan
      }
    }
  }
}

/** A table on wide screens; on phones each row becomes a card, so nothing is off to the side. */
export function Table({ children, className }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLTableElement>(null)

  useEffect(() => {
    const table = ref.current
    if (!table) return
    labelCells(table)
    // Rows also change without this component rendering again, e.g. when one is opened.
    const observer = new MutationObserver(() => labelCells(table))
    observer.observe(table, { childList: true, subtree: true })
    return () => observer.disconnect()
  }, [])

  return (
    <div className={cn('stacked-table overflow-x-auto', className)}>
      <table ref={ref} className="w-full text-sm">{children}</table>
    </div>
  )
}

export function Thead({ children }: { children: ReactNode }) {
  return <thead className="bg-gray-50 border-b border-gray-200">{children}</thead>
}

export function Tbody({ children }: { children: ReactNode }) {
  return <tbody className="divide-y divide-gray-100">{children}</tbody>
}

export function Th({ children, className }: { children?: ReactNode; className?: string }) {
  return (
    <th className={cn('px-4 py-3 text-left text-xs font-semibold text-gray-500 uppercase tracking-wide', className)}>
      {children}
    </th>
  )
}

export function Td({ children, className, onClick }: { children: ReactNode; className?: string; onClick?: (e: React.MouseEvent) => void }) {
  return <td onClick={onClick} className={cn('px-4 py-3 text-gray-700', className)}>{children}</td>
}

export function Tr({ children, className, onClick }: { children: ReactNode; className?: string; onClick?: () => void }) {
  return (
    <tr
      onClick={onClick}
      className={cn('hover:bg-gray-50 transition-colors', onClick && 'cursor-pointer', className)}
    >
      {children}
    </tr>
  )
}
