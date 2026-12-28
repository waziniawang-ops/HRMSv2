import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Input, Select, Textarea } from '@/components/ui/Input'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { Plus, UserCog } from 'lucide-react'
import { fmt } from '@/lib/utils'
import { useAuth, useHasRole } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'
import toast from 'react-hot-toast'

type PCR = { id: string; employee: string; employee_name: string; field_name: string; field_label: string; old_value: string; new_value: string; status: string; created_at: string }

interface Field { name: string; label: string; current: string }
const emptyForm = { field_name: '', new_value: '', reason: '' }

export default function ProfileChanges() {
  const qc = useQueryClient()
  const [page, setPage] = useState(1)
  const { user } = useAuth()
  const isHR = useHasRole('HR_MAKER', 'HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
  // HR comes here to work through what's waiting; everyone else to follow their own.
  const [statusFilter, setStatusFilter] = useState(isHR ? 'PENDING' : '')
  const [modalOpen, setModalOpen] = useState(false)
  const [form, setForm] = useState(emptyForm)
  const { data: fields } = useQuery<Field[]>({
    queryKey: ['profile-change-fields'],
    queryFn: () => api.get('/ess/profile-changes/fields/').then(r => r.data),
    enabled: modalOpen,
  })
  const current = fields?.find(f => f.name === form.field_name)?.current

  const create = useMutation({
    mutationFn: () => api.post('/ess/profile-changes/', { ...form, employee: user?.employee_id }),
    onSuccess: () => {
      toast.success('Request sent to HR')
      qc.invalidateQueries({ queryKey: ['profile-changes'] })
      setModalOpen(false)
    },
    onError: err => toast.error(apiError(err, 'Failed to send the request')),
  })

  const { data, isLoading } = useQuery({
    queryKey: ['profile-changes', page, statusFilter],
    queryFn: () => {
      const params = new URLSearchParams({ page: String(page) })
      if (statusFilter) params.set('status', statusFilter)
      return api.get(`/ess/profile-changes/?${params}`).then(r => r.data)
    },
  })

  const doAction = useMutation({
    mutationFn: ({ id, action, notes }: { id: string; action: string; notes?: string }) => api.post(`/ess/profile-changes/${id}/${action}/`, { review_notes: notes }),
    onSuccess: (_, { action }) => {
      toast.success(action === 'approve' ? 'Approved — the employee record is updated' : 'Rejected')
      qc.invalidateQueries({ queryKey: ['profile-changes'] })
    },
    onError: err => toast.error(apiError(err, 'Action failed')),
  })

  return (
    <AppLayout title="Profile Change Requests">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <Select value={statusFilter} onChange={e => setStatusFilter(e.target.value)} className="w-36">
            <option value="">All Statuses</option>
            {['PENDING','APPROVED','REJECTED'].map(s => <option key={s} value={s}>{s}</option>)}
          </Select>
          {user?.employee_id && (
            <Button className="ml-auto" onClick={() => { setForm(emptyForm); setModalOpen(true) }}><Plus size={16} /> Request a Change</Button>
          )}
        </div>
        <Card>
          {isLoading ? <PageSpinner /> : !data?.results?.length ? (
            <EmptyState icon={UserCog} title="No profile change requests" />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Employee</Th><Th>Field</Th><Th>Old Value</Th><Th>New Value</Th><Th>Requested</Th><Th>Status</Th><Th></Th></tr></Thead>
                <Tbody>
                  {data.results.map((r: PCR) => (
                    <Tr key={r.id}>
                      <Td className="font-medium">{r.employee_name}</Td>
                      <Td><span className="text-xs font-mono bg-gray-100 px-1.5 py-0.5 rounded">{r.field_label || r.field_name}</span></Td>
                      <Td className="text-gray-500 max-w-xs truncate">{r.old_value || '—'}</Td>
                      <Td className="font-medium max-w-xs truncate">{r.new_value}</Td>
                      <Td>{fmt(r.created_at)}</Td>
                      <Td><Badge status={r.status} /></Td>
                      <Td>
                        {r.status === 'PENDING' && isHR && r.employee !== user?.employee_id && (
                          <div className="flex gap-1 justify-end">
                            <button onClick={() => doAction.mutate({ id: r.id, action: 'approve' })} className="text-xs px-2 py-1 bg-green-100 text-green-700 rounded hover:bg-green-200">Approve</button>
                            <button onClick={() => doAction.mutate({ id: r.id, action: 'reject' })} className="text-xs px-2 py-1 bg-red-100 text-red-700 rounded hover:bg-red-200">Reject</button>
                          </div>
                        )}
                      </Td>
                    </Tr>
                  ))}
                </Tbody>
              </Table>
              <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />
            </>
          )}
        </Card>
      </div>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Change My Details">
        <form onSubmit={e => { e.preventDefault(); create.mutate() }} className="space-y-4">
          <Select label="What needs changing? *" required value={form.field_name} onChange={e => setForm(f => ({ ...f, field_name: e.target.value, new_value: '' }))}>
            <option value="">Select…</option>
            {fields?.map(f => <option key={f.name} value={f.name}>{f.label}</option>)}
          </Select>
          {form.field_name && <p className="text-sm text-gray-500">On record now: {current || 'nothing'}</p>}
          <Input label="New Value *" required type={form.field_name === 'date_of_birth' ? 'date' : 'text'} value={form.new_value} onChange={e => setForm(f => ({ ...f, new_value: e.target.value }))} />
          <Textarea label="Reason" value={form.reason} onChange={e => setForm(f => ({ ...f, reason: e.target.value }))} />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={create.isPending}>Send to HR</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
