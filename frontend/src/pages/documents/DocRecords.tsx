import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { Badge } from '@/components/ui/Badge'
import { Select } from '@/components/ui/Input'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { Search, FileText } from 'lucide-react'
import { fmt } from '@/lib/utils'
import api from '@/lib/api'

type DocRecord = {
  id: string; title: string
  category_name: string; employee_name: string | null
  status: string; expiry_date: string | null; created_at: string
}

export default function DocRecords() {
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  const { data, isLoading } = useQuery({
    queryKey: ['doc-records', page, statusFilter],
    queryFn: () => {
      const params = new URLSearchParams({ page: String(page) })
      if (statusFilter) params.set('status', statusFilter)
      return api.get(`/documents/records/?${params}`).then(r => r.data)
    },
  })

  const filtered = search
    ? data?.results?.filter((r: DocRecord) =>
        r.title?.toLowerCase().includes(search.toLowerCase()) ||
        r.employee_name?.toLowerCase().includes(search.toLowerCase()))
    : data?.results

  return (
    <AppLayout title="Document Records">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative flex-1 max-w-sm">
            <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg text-sm w-full focus:outline-none focus:ring-2 focus:ring-orange-500" placeholder="Search title or employee..." value={search} onChange={e => setSearch(e.target.value)} />
          </div>
          <Select value={statusFilter} onChange={e => setStatusFilter(e.target.value)} className="w-36">
            <option value="">All Statuses</option>
            {['ACTIVE','EXPIRED','REVOKED','ARCHIVED'].map(s => <option key={s} value={s}>{s}</option>)}
          </Select>
        </div>

        <Card>
          {isLoading ? <PageSpinner /> : !filtered?.length ? (
            <EmptyState icon={FileText} title="No document records" />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Title</Th><Th>Category</Th><Th>Employee</Th><Th>Created</Th><Th>Expires</Th><Th>Status</Th></tr></Thead>
                <Tbody>
                  {filtered.map((r: DocRecord) => (
                    <Tr key={r.id}>
                      <Td className="font-medium">{r.title}</Td>
                      <Td className="text-gray-600">{r.category_name}</Td>
                      <Td>{r.employee_name || '—'}</Td>
                      <Td>{fmt(r.created_at)}</Td>
                      <Td>{r.expiry_date ? fmt(r.expiry_date) : '—'}</Td>
                      <Td><Badge status={r.status} /></Td>
                    </Tr>
                  ))}
                </Tbody>
              </Table>
              {!search && <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />}
            </>
          )}
        </Card>
      </div>
    </AppLayout>
  )
}
