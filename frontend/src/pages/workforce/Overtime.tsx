import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Modal } from '@/components/ui/Modal'
import { Input, Select, Textarea } from '@/components/ui/Input'
import { DatePicker } from '@/components/ui/DatePicker'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { Plus, Timer, Pencil, Trash2 } from 'lucide-react'
import { fmt } from '@/lib/utils'
import { EmployeeSelect } from '@/components/ui/EmployeeSelect'
import { WorkflowActions, type WorkflowAction } from '@/components/ui/WorkflowActions'
import { useAuth, useHasRole } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'
import toast from 'react-hot-toast'

type OT = { id: string; employee: string; employee_name: string; date: string; hours_requested: string; hours_approved: string; reason: string; status: string; approval_status: string | null }

const HR = ['HR_MAKER', 'HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN']
const IN_REVIEW = ['SUBMITTED', 'IN_REVIEW', 'RESUBMITTED']
const OPEN = ['PENDING']
const emptyForm = { employee: '', date: '', hours_requested: '', reason: '' }

export default function Overtime() {
  const qc = useQueryClient()
  const { user } = useAuth()
  const isHR = useHasRole(...HR)
  const [page, setPage] = useState(1)
  const [statusFilter, setStatusFilter] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<OT | null>(null)
  const [form, setForm] = useState(emptyForm)

  const { data, isLoading } = useQuery({
    queryKey: ['overtime', page, statusFilter],
    queryFn: () => {
      const params = new URLSearchParams({ page: String(page) })
      if (statusFilter) params.set('status', statusFilter)
      return api.get(`/workforce/overtime/?${params}`).then(r => r.data)
    },
  })

  // A running approval is decided on the Workflow page, step by step.
  function actionsFor(r: OT): WorkflowAction[] {
    if (!OPEN.includes(r.status) || IN_REVIEW.includes(r.approval_status ?? '')) return []
    const mine = r.employee === user?.employee_id
    return [
      ...(mine || isHR ? [{ label: 'Send for approval', action: 'submit_for_approval' }] : []),
      ...(isHR && !mine && r.status === 'PENDING' ? [{ label: 'Approve', action: 'approve', tone: 'good' as const }] : []),
    ]
  }
  const canEdit = (r: OT) =>
    OPEN.includes(r.status) && !IN_REVIEW.includes(r.approval_status ?? '') && (isHR || r.employee === user?.employee_id)

  function openCreate() {
    setEditing(null)
    setForm({ ...emptyForm, employee: isHR ? '' : user?.employee_id ?? '' })
    setModalOpen(true)
  }

  function openEdit(ot: OT) {
    setEditing(ot)
    setForm({
      employee: ot.employee,
      date: ot.date ?? '',
      hours_requested: String(ot.hours_requested),
      reason: ot.reason ?? '',
    })
    setModalOpen(true)
  }

  function closeModal() { setModalOpen(false); setEditing(null); setForm(emptyForm) }

  const create = useMutation({
    mutationFn: async (body: object) => {
      const { data: made } = await api.post('/workforce/overtime/', body)
      await api.post(`/workforce/overtime/${made.id}/submit_for_approval/`).catch(err => {
        throw new Error(`Saved, but not sent for approval: ${apiError(err, 'please try again from the list')}`)
      })
    },
    onSuccess: () => { toast.success('OT request sent for approval'); qc.invalidateQueries({ queryKey: ['overtime'] }); closeModal() },
    onError: err => {
      const saved = err instanceof Error && err.message.startsWith('Saved,')
      toast.error(saved ? err.message : apiError(err, 'Failed to submit'))
      if (saved) { qc.invalidateQueries({ queryKey: ['overtime'] }); closeModal() }
    },
  })

  const update = useMutation({
    mutationFn: ({ id, ...body }: typeof emptyForm & { id: string }) => api.patch(`/workforce/overtime/${id}/`, body),
    onSuccess: () => { toast.success('OT request updated'); qc.invalidateQueries({ queryKey: ['overtime'] }); closeModal() },
    onError: err => toast.error(apiError(err, 'Failed to update')),
  })

  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/workforce/overtime/${id}/`),
    onSuccess: () => { toast.success('OT request deleted'); qc.invalidateQueries({ queryKey: ['overtime'] }) },
    onError: err => toast.error(apiError(err, 'Cannot delete OT request')),
  })

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    const payload = { ...form, hours_requested: Number(form.hours_requested) }
    if (editing) update.mutate({ id: editing.id, ...payload } as unknown as typeof emptyForm & { id: string })
    else create.mutate(payload)
  }

  function handleDelete(ot: OT) {
    if (!window.confirm(`Delete OT request for "${ot.employee_name}"? This cannot be undone.`)) return
    remove.mutate(ot.id)
  }

  const isPending = create.isPending || update.isPending

  return (
    <AppLayout title="Overtime Requests">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Select value={statusFilter} onChange={e => setStatusFilter(e.target.value)} className="w-44">
            <option value="">All Statuses</option>
            {['PENDING','APPROVED','REJECTED','CANCELLED'].map(s => <option key={s} value={s}>{s}</option>)}
          </Select>
          <Button onClick={openCreate}><Plus size={16} /> New OT Request</Button>
        </div>

        <Card>
          {isLoading ? <PageSpinner /> : !data?.results?.length ? (
            <EmptyState icon={Timer} title="No overtime requests" action={<Button onClick={openCreate}><Plus size={16} />New Request</Button>} />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Employee</Th><Th>Date</Th><Th>Requested (h)</Th><Th>Approved (h)</Th><Th>Status</Th><Th>Reason</Th><Th></Th></tr></Thead>
                <Tbody>
                  {data.results.map((ot: OT) => (
                    <Tr key={ot.id}>
                      <Td className="font-medium text-gray-900">{ot.employee_name || '—'}</Td>
                      <Td>{fmt(ot.date)}</Td>
                      <Td className="font-semibold">{ot.hours_requested}h</Td>
                      <Td className="font-semibold text-green-700">{ot.hours_approved ? `${ot.hours_approved}h` : '—'}</Td>
                      <Td><Badge status={ot.status} />{IN_REVIEW.includes(ot.approval_status ?? '') && <span className="ml-1 text-xs text-gray-400">with approver</span>}{ot.status === 'PENDING' && ot.approval_status === 'RETURNED' && <span className="ml-1 text-xs text-orange-600">returned — please correct</span>}</Td>
                      <Td className="text-gray-500 max-w-xs truncate">{ot.reason || '—'}</Td>
                      <Td>
                        <div className="flex items-center gap-2 justify-end">
                          <WorkflowActions baseUrl="/workforce/overtime/" id={ot.id} queryKey="overtime" actions={actionsFor(ot)} />
                          {canEdit(ot) && <>
                          <button onClick={() => openEdit(ot)} className="p-1.5 text-gray-400 hover:text-orange-600 hover:bg-orange-50 rounded-lg transition-colors" title="Edit"><Pencil size={15} /></button>
                          <button onClick={() => handleDelete(ot)} className="p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 rounded-lg transition-colors" title="Delete"><Trash2 size={15} /></button>
                          </>}
                        </div>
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

      <Modal open={modalOpen} onClose={closeModal} title={editing ? 'Edit OT Request' : 'New Overtime Request'}>
        <form onSubmit={handleSubmit} className="space-y-4">
          <EmployeeSelect value={form.employee} onChange={employee => setForm(f => ({ ...f, employee }))} disabled={!!editing} />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <DatePicker label="Date" required value={form.date} onChange={v => setForm(f => ({ ...f, date: v }))} />
            <Input label="Hours Requested *" type="number" step="0.5" value={form.hours_requested} onChange={e => setForm(f => ({ ...f, hours_requested: e.target.value }))} required />
          </div>
          <Textarea label="Reason *" value={form.reason} onChange={e => setForm(f => ({ ...f, reason: e.target.value }))} required />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={closeModal}>Cancel</Button>
            <Button type="submit" loading={isPending}>{editing ? 'Save Changes' : 'Submit'}</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
