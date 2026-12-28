import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { BookOpen } from 'lucide-react'
import toast from 'react-hot-toast'
import { AppLayout } from '@/components/layout/AppLayout'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Modal } from '@/components/ui/Modal'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { fmt } from '@/lib/utils'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'

interface Policy {
  id: string; name: string; version: string; category_name: string; content: string
  effective_date: string | null; requires_acknowledgement: boolean
  acknowledgement_deadline: string | null; document_file: string | null
}

export default function MyPolicies() {
  const qc = useQueryClient()
  const [page, setPage] = useState(1)
  const [reading, setReading] = useState<Policy | null>(null)

  const { data, isLoading } = useQuery<{ count: number; results: Policy[] }>({
    queryKey: ['published-policies', page],
    queryFn: () => api.get(`/documents/policies/?status=PUBLISHED&page=${page}`).then(r => r.data),
  })
  const { data: pending } = useQuery<Policy[]>({
    queryKey: ['pending-policies'],
    queryFn: () => api.get('/documents/policies/pending_acknowledgements/').then(r => r.data),
  })
  const mustAcknowledge = (p: Policy) => Boolean(pending?.some(x => x.id === p.id))

  const acknowledge = useMutation({
    mutationFn: (id: string) => api.post(`/documents/policies/${id}/acknowledge/`),
    onSuccess: () => {
      toast.success('Thank you — your acknowledgement is recorded')
      qc.invalidateQueries({ queryKey: ['pending-policies'] })
      setReading(null)
    },
    onError: err => toast.error(apiError(err, 'Could not record your acknowledgement')),
  })

  return (
    <AppLayout title="My Policies">
      <Card>
        {isLoading ? <PageSpinner /> : !data?.results?.length ? (
          <EmptyState icon={BookOpen} title="No published policies" />
        ) : (
          <>
            <Table>
              <Thead><tr><Th>Policy</Th><Th>Category</Th><Th>Version</Th><Th>Effective</Th><Th>Acknowledge By</Th><Th></Th></tr></Thead>
              <Tbody>
                {data.results.map(p => (
                  <Tr key={p.id}>
                    <Td className="font-medium">{p.name}</Td>
                    <Td>{p.category_name}</Td>
                    <Td>{p.version}</Td>
                    <Td>{fmt(p.effective_date)}</Td>
                    <Td>{!p.requires_acknowledgement ? '—' : mustAcknowledge(p)
                      ? <span className="font-medium text-orange-600">{p.acknowledgement_deadline ? fmt(p.acknowledgement_deadline) : 'Needed'}</span>
                      : <span className="text-green-700">Acknowledged</span>}</Td>
                    <Td><Button size="sm" variant="secondary" onClick={() => setReading(p)}>Read</Button></Td>
                  </Tr>
                ))}
              </Tbody>
            </Table>
            <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />
          </>
        )}
      </Card>

      <Modal open={!!reading} onClose={() => setReading(null)} title={reading ? `${reading.name} (v${reading.version})` : ''} size="lg">
        {reading && (
          <div className="space-y-4">
            <div className="max-h-96 overflow-y-auto whitespace-pre-wrap text-sm text-gray-700">{reading.content}</div>
            {reading.document_file && (
              <a href={reading.document_file} target="_blank" rel="noreferrer" className="text-sm text-orange-600 hover:underline">Open the document</a>
            )}
            <div className="flex justify-end gap-3">
              <Button variant="secondary" onClick={() => setReading(null)}>Close</Button>
              {mustAcknowledge(reading) && (
                <Button loading={acknowledge.isPending} onClick={() => acknowledge.mutate(reading.id)}>I have read and understood this</Button>
              )}
            </div>
          </div>
        )}
      </Modal>
    </AppLayout>
  )
}
