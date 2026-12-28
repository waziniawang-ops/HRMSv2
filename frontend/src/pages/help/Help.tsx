import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ChevronRight, CircleHelp, Search } from 'lucide-react'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { PageSpinner } from '@/components/ui/Spinner'
import api from '@/lib/api'

interface Guide { id: string; slug: string; title: string; category_name: string }

const FIRST = 'Getting started'

export default function Help() {
  const [search, setSearch] = useState('')
  const term = search.trim()
  const { data, isLoading, isError } = useQuery<Guide[]>({
    queryKey: ['help-guides', term],
    queryFn: () => api.get('/help/guides/', { params: { search: term || undefined } }).then(r => r.data),
    placeholderData: keepPreviousData,
  })

  const groups = new Map<string, Guide[]>()
  for (const g of data ?? []) groups.set(g.category_name, [...(groups.get(g.category_name) ?? []), g])
  const ordered = [...groups].sort(([a], [b]) => Number(b === FIRST) - Number(a === FIRST) || a.localeCompare(b))

  return (
    <AppLayout title="Help">
      <div className="mx-auto max-w-4xl space-y-6">
        <div className="relative">
          <Search size={18} className="absolute left-4 top-1/2 -translate-y-1/2 text-gray-400" />
          <input
            aria-label="Search the guides"
            className="w-full rounded-xl border border-gray-300 bg-white py-3 pl-11 pr-4 text-sm focus:outline-none focus:ring-2 focus:ring-orange-500"
            placeholder="What do you need help with? Try “leave” or “payslip”"
            value={search}
            onChange={e => setSearch(e.target.value)}
          />
        </div>

        {isLoading ? <PageSpinner /> : isError ? (
          <EmptyState icon={CircleHelp} title="The guides could not be loaded" description="Please try again in a moment." />
        ) : !ordered.length ? (
          <EmptyState icon={CircleHelp} title={term ? `Nothing found for “${term}”` : 'No guides yet'} description={term ? 'Try a different or shorter word, or ask HR.' : undefined} />
        ) : (
          <div className="grid grid-cols-1 items-start gap-4 md:grid-cols-2">
            {ordered.map(([category, guides]) => (
              <Card key={category} className="overflow-hidden">
                <h2 className="px-4 pt-4 pb-2 text-sm font-semibold text-gray-900 sm:px-5">{category}</h2>
                <ul className="divide-y divide-gray-100">
                  {guides.map(g => (
                    <li key={g.id}>
                      <Link to={`/help/${g.slug}`} className="flex items-center justify-between gap-3 px-4 py-3 text-sm text-gray-700 hover:bg-orange-50 hover:text-orange-800 sm:px-5">
                        {g.title}<ChevronRight size={16} className="shrink-0 text-gray-300" />
                      </Link>
                    </li>
                  ))}
                </ul>
              </Card>
            ))}
          </div>
        )}
      </div>
    </AppLayout>
  )
}
