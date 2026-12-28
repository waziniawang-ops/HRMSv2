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
import { Plus, Search, Calendar, Pencil, Trash2 } from 'lucide-react'
import { fmt } from '@/lib/utils'
import { EmployeeSelect } from '@/components/ui/EmployeeSelect'
import { WorkflowActions, type WorkflowAction } from '@/components/ui/WorkflowActions'
import { useAuth, useHasRole } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'
import toast from 'react-hot-toast'

type LeaveRequest = {
  id: string; employee: string; leave_type: string
  employee_name: string; leave_type_name: string
  start_date: string; end_date: string; days_requested: string; status: string; reason: string
  approval_status: string | null
}
interface Balance { id: string; leave_type_name: string; available_days: string; entitled_days: string; carried_forward: string; pending_days: string }

const HR = ['HR_MAKER', 'HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN']
const IN_REVIEW = ['SUBMITTED', 'IN_REVIEW', 'RESUBMITTED']
const OPEN = ['DRAFT', 'PENDING']
const emptyForm = { employee: '', leave_type: '', start_date: '', end_date: '', reason: '' }

interface Count { days: string; holidays: { date: string; name: string }[] }
const plural = (days: number) => `${days} ${days === 1 ? 'day' : 'days'}`
const countUrl = '/workforce/leave-requests/count_days/'

const today = () => new Date().toLocaleDateString('en-CA') // YYYY-MM-DD, local time

export default function LeaveRequests() {
  const qc = useQueryClient()
  const { user } = useAuth()
  const isHR = useHasRole(...HR)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<LeaveRequest | null>(null)
  const [leaveTypes, setLeaveTypes] = useState<{ id: string; name: string }[]>([])
  const [form, setForm] = useState(emptyForm)
  const [halfDay, setHalfDay] = useState(false)
  // Days HR typed instead of the counted ones; null means use the count.
  const [byHand, setByHand] = useState<string | null>(null)

  const dates = { leave_type: form.leave_type, start_date: form.start_date, end_date: form.end_date }
  const datesReady = Boolean(form.leave_type && form.start_date && form.end_date)
  const { data: count, error: countError, isFetching: counting } = useQuery<Count>({
    queryKey: ['leave-days', dates],
    queryFn: () => api.get(countUrl, { params: dates }).then(r => r.data),
    enabled: modalOpen && datesReady,
    retry: false,
    staleTime: 0,
  })
  const counted = count ? Number(count.days) : null
  // HR can set the days for others, such as shift staff, but not for themselves.
  const mayOverride = isHR && !!form.employee && form.employee !== user?.employee_id
  // With the same dates, days HR once set by hand stay when the employee edits the request.
  const keepDays = !!editing && !mayOverride && byHand !== null
    && editing.start_date === form.start_date && editing.end_date === form.end_date
  const days = (mayOverride || keepDays) && byHand !== null ? Number(byHand) : counted === null ? null : counted - (halfDay ? 0.5 : 0)

  const { data, isLoading } = useQuery({
    queryKey: ['leave-requests', page, search, statusFilter],
    queryFn: () => {
      const params = new URLSearchParams({ page: String(page) })
      if (statusFilter) params.set('status', statusFilter)
      return api.get(`/workforce/leave-requests/?${params}`).then(r => r.data)
    },
  })

  const { data: balances } = useQuery<Balance[]>({
    // Under 'leave-requests' so that anything changing a request refreshes it too.
    queryKey: ['leave-requests', 'my-balances'],
    queryFn: () => api.get('/workforce/leave-balances/my_balances/').then(r => r.data),
    enabled: Boolean(user?.employee_id),
  })

  // A running approval is decided on the Workflow page, step by step.
  function actionsFor(r: LeaveRequest): WorkflowAction[] {
    const mine = r.employee === user?.employee_id
    const inReview = r.status === 'PENDING' && IN_REVIEW.includes(r.approval_status ?? '')
    // Staff can withdraw leave until it starts; after that it takes HR.
    const mayCancel = r.status === 'PENDING' ? mine || isHR : r.status === 'APPROVED' && (mine ? r.start_date > today() : isHR)
    const cancel: WorkflowAction[] = mayCancel ? [{
      label: 'Cancel leave', action: 'cancel', tone: 'bad',
      confirm: `Cancel ${r.employee_name}'s ${r.leave_type_name} from ${fmt(r.start_date)}? The days go back to the balance.`,
    }] : []
    if (!OPEN.includes(r.status) || inReview) return cancel
    return [
      ...(mine || isHR ? [{ label: 'Send for approval', action: 'submit_for_approval' }] : []),
      ...(isHR && !mine && r.status === 'PENDING' ? [
        { label: 'Approve', action: 'approve', tone: 'good' as const },
        { label: 'Reject', action: 'reject', tone: 'bad' as const, reasonField: 'notes' },
      ] : []),
      ...cancel,
    ]
  }
  const canEdit = (r: LeaveRequest) =>
    OPEN.includes(r.status) && !IN_REVIEW.includes(r.approval_status ?? '') && (isHR || r.employee === user?.employee_id)

  function loadDropdowns() {
    return api.get('/workforce/leave-types/?page_size=100').then(r => setLeaveTypes(r.data.results))
  }

  function openCreate() {
    setEditing(null)
    setHalfDay(false)
    setByHand(null)
    setForm({ ...emptyForm, employee: isHR ? '' : user?.employee_id ?? '' })
    loadDropdowns().then(() => setModalOpen(true))
  }

  function openEdit(r: LeaveRequest) {
    setEditing(r)
    setForm({
      employee: r.employee,
      leave_type: r.leave_type,
      start_date: r.start_date ?? '',
      end_date: r.end_date ?? '',
      reason: r.reason ?? '',
    })
    setHalfDay(false)
    setByHand(null)
    // Show the saved days as what they are: the full count, a half day less, or set by hand.
    const saved = Number(r.days_requested)
    const sameDates = { leave_type: r.leave_type, start_date: r.start_date, end_date: r.end_date }
    Promise.all([
      loadDropdowns(),
      api.get<Count>(countUrl, { params: sameDates }).then(res => {
        const full = Number(res.data.days)
        if (saved === full - 0.5) setHalfDay(true)
        else if (saved !== full) setByHand(String(saved))
      }).catch(() => setByHand(String(saved))),
    ]).then(() => setModalOpen(true))
  }

  function closeModal() { setModalOpen(false); setEditing(null); setForm(emptyForm) }

  const create = useMutation({
    // Asking for leave means sending it to the approvers, not just saving a draft.
    mutationFn: async (body: object) => {
      const { data: made } = await api.post('/workforce/leave-requests/', body)
      await api.post(`/workforce/leave-requests/${made.id}/submit_for_approval/`).catch(err => {
        throw new Error(`Saved, but not sent for approval: ${apiError(err, 'please try again from the list')}`)
      })
    },
    onSuccess: () => { toast.success('Leave request sent for approval'); qc.invalidateQueries({ queryKey: ['leave-requests'] }); closeModal() },
    onError: err => {
      const saved = err instanceof Error && err.message.startsWith('Saved,')
      toast.error(saved ? err.message : apiError(err, 'Failed to create request'))
      if (saved) { qc.invalidateQueries({ queryKey: ['leave-requests'] }); closeModal() }
    },
  })

  const update = useMutation({
    mutationFn: ({ id, ...body }: { id: string; reason: string }) => api.patch(`/workforce/leave-requests/${id}/`, body),
    onSuccess: () => { toast.success('Request updated'); qc.invalidateQueries({ queryKey: ['leave-requests'] }); closeModal() },
    onError: err => toast.error(apiError(err, 'Failed to update request')),
  })

  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/workforce/leave-requests/${id}/`),
    onSuccess: () => { toast.success('Request deleted'); qc.invalidateQueries({ queryKey: ['leave-requests'] }) },
    onError: err => toast.error(apiError(err, 'Cannot delete request')),
  })

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    const payload = { ...form, days_requested: days }
    if (editing) update.mutate(keepDays ? { id: editing.id, reason: form.reason } : { id: editing.id, ...payload })
    else create.mutate(payload)
  }

  function handleDelete(r: LeaveRequest) {
    if (!window.confirm(`Delete leave request for "${r.employee_name}"? This cannot be undone.`)) return
    remove.mutate(r.id)
  }

  const filtered = search
    ? data?.results?.filter((r: LeaveRequest) => r.employee_name?.toLowerCase().includes(search.toLowerCase()))
    : data?.results

  const isPending = create.isPending || update.isPending

  return (
    <AppLayout title="Leave Requests">
      <div className="space-y-4">
        {!!balances?.length && (
          <div className="flex flex-wrap gap-3">
            {balances.map(b => (
              <div key={b.id} className="bg-white border border-gray-200 rounded-lg px-4 py-2">
                <p className="text-xs text-gray-500">{b.leave_type_name}</p>
                <p className="text-sm font-semibold text-gray-900">{Number(b.available_days)} of {Number(b.entitled_days) + Number(b.carried_forward)} days left</p>
                {Number(b.pending_days) > 0 && <p className="text-xs text-gray-400">{Number(b.pending_days)} waiting for approval</p>}
              </div>
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 flex-1">
            <div className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg text-sm w-64 focus:outline-none focus:ring-2 focus:ring-orange-500" placeholder="Search employee..." value={search} onChange={e => setSearch(e.target.value)} />
            </div>
            <Select value={statusFilter} onChange={e => setStatusFilter(e.target.value)} className="w-40">
              <option value="">All Statuses</option>
              {['DRAFT','PENDING','APPROVED','REJECTED','CANCELLED'].map(s => <option key={s} value={s}>{s}</option>)}
            </Select>
          </div>
          <Button onClick={openCreate}><Plus size={16} /> New Request</Button>
        </div>

        <Card>
          {isLoading ? <PageSpinner /> : !filtered?.length ? (
            <EmptyState icon={Calendar} title="No leave requests" action={<Button onClick={openCreate}><Plus size={16} />New Request</Button>} />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Employee</Th><Th>Leave Type</Th><Th>From</Th><Th>To</Th><Th>Days</Th><Th>Status</Th><Th>Reason</Th><Th></Th></tr></Thead>
                <Tbody>
                  {filtered.map((r: LeaveRequest) => (
                    <Tr key={r.id}>
                      <Td className="font-medium text-gray-900">{r.employee_name || '—'}</Td>
                      <Td>{r.leave_type_name || '—'}</Td>
                      <Td>{fmt(r.start_date)}</Td>
                      <Td>{fmt(r.end_date)}</Td>
                      <Td className="font-semibold">{Number(r.days_requested)}d</Td>
                      <Td><Badge status={r.status} />{IN_REVIEW.includes(r.approval_status ?? '') && <span className="ml-1 text-xs text-gray-400">with approver</span>}{r.status === 'PENDING' && r.approval_status === 'RETURNED' && <span className="ml-1 text-xs text-orange-600">returned — please correct</span>}</Td>
                      <Td className="text-gray-500 max-w-xs truncate">{r.reason || '—'}</Td>
                      <Td>
                        <div className="flex items-center gap-2 justify-end">
                          <WorkflowActions baseUrl="/workforce/leave-requests/" id={r.id} queryKey="leave-requests" actions={actionsFor(r)} />
                          {canEdit(r) && <>
                          <button onClick={() => openEdit(r)} className="p-1.5 text-gray-400 hover:text-orange-600 hover:bg-orange-50 rounded-lg transition-colors" title="Edit"><Pencil size={15} /></button>
                          <button onClick={() => handleDelete(r)} className="p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 rounded-lg transition-colors" title="Delete"><Trash2 size={15} /></button>
                          </>}
                        </div>
                      </Td>
                    </Tr>
                  ))}
                </Tbody>
              </Table>
              {!search && <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />}
            </>
          )}
        </Card>
      </div>

      <Modal open={modalOpen} onClose={closeModal} title={editing ? 'Edit Leave Request' : 'New Leave Request'}>
        <form onSubmit={handleSubmit} className="space-y-4">
          <EmployeeSelect value={form.employee} onChange={employee => setForm(f => ({ ...f, employee }))} disabled={!!editing} />
          <Select label="Leave Type *" value={form.leave_type} onChange={e => setForm(f => ({ ...f, leave_type: e.target.value }))} required disabled={!!editing}>
            <option value="">Select leave type…</option>
            {leaveTypes.map(lt => <option key={lt.id} value={lt.id}>{lt.name}</option>)}
          </Select>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <DatePicker label="Start Date" required value={form.start_date} onChange={v => setForm(f => ({ ...f, start_date: v }))} />
            <DatePicker label="End Date" required value={form.end_date} onChange={v => setForm(f => ({ ...f, end_date: v }))} />
          </div>
          {datesReady && (
            <div className="rounded-lg bg-gray-50 border border-gray-200 px-3 py-2 text-sm space-y-2">
              {countError ? <p className="text-red-600">{apiError(countError, 'Could not count the days')}</p> : counted === null ? (
                <p className="text-gray-500">Counting the days…</p>
              ) : (
                <>
                  <p className="font-semibold text-gray-900">{plural(days ?? 0)} of leave</p>
                  {!!count?.holidays.length && (
                    <p className="text-xs text-gray-500">Not counted: {count.holidays.map(h => `${h.name} (${fmt(h.date)})`).join(', ')}</p>
                  )}
                  {counted === 0 && !days && byHand === null && (
                    <p className="text-red-600">There are no working days in these dates. {mayOverride ? 'For shift staff, set the days by hand.' : 'If you work shifts, ask HR to enter this leave for you.'}</p>
                  )}
                  {counted > 0.5 && !keepDays && (byHand === null || !mayOverride) && (
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={halfDay} onChange={e => setHalfDay(e.target.checked)} /> One of these is a half day
                    </label>
                  )}
                  {mayOverride && (
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={byHand !== null} onChange={e => setByHand(e.target.checked ? String(days || '') : null)} /> Set the days by hand
                    </label>
                  )}
                  {mayOverride && byHand !== null && (
                    <Input aria-label="Days" type="number" min="0.5" step="0.5" required value={byHand} onChange={e => setByHand(e.target.value)} />
                  )}
                </>
              )}
            </div>
          )}
          <Textarea label="Reason" value={form.reason} onChange={e => setForm(f => ({ ...f, reason: e.target.value }))} />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={closeModal}>Cancel</Button>
            <Button type="submit" loading={isPending} disabled={!days || counting}>{editing ? 'Save Changes' : 'Submit Request'}</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
