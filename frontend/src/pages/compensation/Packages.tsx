import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Modal } from '@/components/ui/Modal'
import { Input, Select } from '@/components/ui/Input'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { Plus, Search, DollarSign } from 'lucide-react'
import { fmt } from '@/lib/utils'
import api from '@/lib/api'
import { apiError } from '@/lib/apiError'
import { WorkflowActions, type WorkflowAction } from '@/components/ui/WorkflowActions'
import toast from 'react-hot-toast'

type Package = { id: string; employee: string; employee_name: string; employee_number: string; effective_date: string; valid_to: string | null; total_ctc: string; currency: string; status: string; stage: string; approval_status: string | null; approval_comment: string; components: { component_id?: string; component_name: string; code?: string; amount: string }[] }
interface Component { id: string; code: string; name: string; category: string }

const emptyForm = { employee: '', effective_date: '', currency: 'BND' }

// With the approvers. Otherwise a draft is new, or was sent back to be corrected.
const inReview = (r: Package) => ['SUBMITTED', 'IN_REVIEW', 'RESUBMITTED'].includes(r.approval_status ?? '')
const sentBack = (r: Package) => r.status === 'DRAFT' && ['REJECTED', 'RETURNED'].includes(r.approval_status ?? '')

function actionsFor(r: Package): WorkflowAction[] {
  if (r.status !== 'DRAFT') return []
  if (!inReview(r)) return [{ label: sentBack(r) ? 'Submit again' : 'Submit', action: 'submit_for_approval' }]
  return [
    { label: 'Approve', action: 'approve', tone: 'good' },
    { label: 'Reject', action: 'reject', tone: 'bad', reasonField: 'comment' },
  ]
}

export default function Packages() {
  const qc = useQueryClient()
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<Package | null>(null)
  const [form, setForm] = useState(emptyForm)
  // Monthly amount per salary component.
  const [amounts, setAmounts] = useState<Record<string, string>>({})
  // An approved package saved as one figure, being split up.
  const [splitting, setSplitting] = useState<Package | null>(null)
  const [employees, setEmployees] = useState<{ id: string; employee_number: string; full_name: string }[]>([])

  const { data, isLoading } = useQuery({
    queryKey: ['comp-packages', page, statusFilter],
    queryFn: () => {
      const params = new URLSearchParams({ page: String(page) })
      if (statusFilter) params.set('stage', statusFilter)
      return api.get(`/compensation/employee-packages/?${params}`).then(r => r.data)
    },
  })

  const { data: components } = useQuery<Component[]>({
    queryKey: ['salary-components'],
    queryFn: () => api.get('/compensation/salary-components/?is_active=true&page_size=100').then(r => r.data.results),
  })
  // Basic pay first; overtime and bonuses aren't part of a monthly package.
  const usable = (components ?? []).filter(c => !['OVERTIME', 'BONUS'].includes(c.category))
    .sort((a, b) => Number(b.category === 'BASIC') - Number(a.category === 'BASIC'))
  const breakdown = usable.filter(c => Number(amounts[c.id]) > 0).map(c => ({ component_id: c.id, amount: amounts[c.id] }))
  const total = Math.round(breakdown.reduce((sum, c) => sum + Number(c.amount) * 100, 0)) / 100

  function openEdit(r: Package) {
    setEditing(r)
    setForm({ employee: r.employee, effective_date: r.effective_date, currency: r.currency })
    setAmounts(Object.fromEntries(usable.flatMap(c => {
      const saved = r.components.find(x => x.component_id === c.id || x.code === c.code)
      return saved ? [[c.id, saved.amount]] : []
    })))
    setModalOpen(true)
  }

  function openCreate() {
    setEditing(null)
    setForm(emptyForm)
    setAmounts({})
    api.get('/core/employees/?page_size=200').then(r => setEmployees(r.data.results || []))
    setModalOpen(true)
  }

  const create = useMutation({
    mutationFn: (body: object) => editing
      ? api.patch(`/compensation/employee-packages/${editing.id}/`, body)
      : api.post('/compensation/employee-packages/', body),
    onSuccess: () => { toast.success(editing ? 'Package updated' : 'Package created'); qc.invalidateQueries({ queryKey: ['comp-packages'] }); setModalOpen(false) },
    onError: err => toast.error(apiError(err, 'Failed to save the package')),
  })

  const split = useMutation({
    mutationFn: (id: string) => api.post(`/compensation/employee-packages/${id}/add_breakdown/`, { components: breakdown }),
    onSuccess: () => { toast.success('Breakdown saved'); qc.invalidateQueries({ queryKey: ['comp-packages'] }); setSplitting(null) },
    onError: err => toast.error(apiError(err, 'Failed to save the breakdown')),
  })

  const amountFields = (
    <div>
      <p className="text-sm font-medium text-gray-700 mb-2">Monthly amounts</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {usable.map(c => (
          <Input key={c.id} label={c.category === 'BASIC' ? `${c.name} *` : c.name} type="number" min="0" step="0.01" required={c.category === 'BASIC'} value={amounts[c.id] ?? ''} onChange={e => setAmounts(a => ({ ...a, [c.id]: e.target.value }))} />
        ))}
      </div>
      <p className="mt-2 text-xs text-gray-500">SPK, TAP/SCP and overtime are worked out from basic salary only.</p>
    </div>
  )

  const filtered = search ? data?.results?.filter((r: Package) => r.employee_name?.toLowerCase().includes(search.toLowerCase())) : data?.results

  return (
    <AppLayout title="Compensation Packages">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 flex-1">
            <div className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg text-sm w-64 focus:outline-none focus:ring-2 focus:ring-orange-500" placeholder="Search employee..." value={search} onChange={e => setSearch(e.target.value)} />
            </div>
            <Select value={statusFilter} onChange={e => { setStatusFilter(e.target.value); setPage(1) }} className="w-36">
              <option value="">All Statuses</option>
              {['DRAFT','SCHEDULED','ACTIVE','SUPERSEDED'].map(s => <option key={s} value={s}>{s}</option>)}
            </Select>
          </div>
          <Button onClick={openCreate}><Plus size={16} /> New Package</Button>
        </div>
        <Card>
          {isLoading ? <PageSpinner /> : !filtered?.length ? (
            <EmptyState icon={DollarSign} title="No packages" action={<Button onClick={openCreate}><Plus size={16} />New Package</Button>} />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Employee</Th><Th>Effective Date</Th><Th>Valid To</Th><Th>Monthly Total</Th><Th>Currency</Th><Th>Status</Th><Th></Th></tr></Thead>
                <Tbody>
                  {filtered.map((r: Package) => (
                    <Tr key={r.id}>
                      <Td><div className="font-medium">{r.employee_name}</div><div className="text-xs text-gray-400">{r.employee_number}</div></Td>
                      <Td>{fmt(r.effective_date)}</Td>
                      <Td>{r.valid_to ? fmt(r.valid_to) : '—'}</Td>
                      <Td className="font-semibold">{Number(r.total_ctc).toLocaleString()}
                        <span className="block text-xs font-normal text-gray-400">{r.components.length ? r.components.map(c => `${c.component_name ?? c.code} ${Number(c.amount).toLocaleString()}`).join(' · ') : 'No breakdown'}</span>
                      </Td>
                      <Td>{r.currency}</Td>
                      <Td>
                        <Badge status={r.stage} />
                        {r.status === 'DRAFT' && inReview(r) && <span className="block mt-1 text-xs text-gray-400">with approver</span>}
                        {sentBack(r) && (
                          <span className="block mt-1 max-w-56 text-xs text-orange-600">
                            {r.approval_status === 'REJECTED' ? 'Rejected' : 'Returned'}{r.approval_comment && `: ${r.approval_comment}`}
                          </span>
                        )}
                      </Td>
                      <Td>
                        <div className="flex gap-2 justify-end">
                          {['ACTIVE', 'SCHEDULED'].includes(r.stage) && !r.components.length && (
                            <button onClick={() => { setAmounts({}); setSplitting(r) }} className="text-xs px-2 py-1 bg-orange-100 text-orange-700 rounded hover:bg-orange-200 whitespace-nowrap">Add breakdown</button>
                          )}
                          {r.status === 'DRAFT' && !inReview(r) && (
                            <button onClick={() => openEdit(r)} className="text-xs px-2 py-1 bg-gray-100 text-gray-700 rounded hover:bg-gray-200">Edit</button>
                          )}
                          <WorkflowActions baseUrl="/compensation/employee-packages/" id={r.id} queryKey="comp-packages" actions={actionsFor(r)} />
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
      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? `Edit Package: ${editing.employee_name}` : 'New Compensation Package'}>
        <form onSubmit={e => { e.preventDefault(); create.mutate({ ...form, components: breakdown, total_ctc: total }) }} className="space-y-4">
          {!editing && (
            <Select label="Employee *" value={form.employee} onChange={e => setForm(f => ({ ...f, employee: e.target.value }))} required>
              <option value="">Select employee…</option>
              {employees.map(e => <option key={e.id} value={e.id}>{e.full_name} ({e.employee_number})</option>)}
            </Select>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input label="Effective Date *" type="date" value={form.effective_date} onChange={e => setForm(f => ({ ...f, effective_date: e.target.value }))} required />
            <Select label="Currency" value={form.currency} onChange={e => setForm(f => ({ ...f, currency: e.target.value }))}>
              {['BND','USD','SGD','MYR'].map(c => <option key={c} value={c}>{c}</option>)}
            </Select>
          </div>
          {amountFields}
          <p className="text-sm font-semibold text-gray-900">Monthly total: {total.toLocaleString('en-MY', { minimumFractionDigits: 2 })}</p>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={create.isPending}>{editing ? 'Save Changes' : 'Create Package'}</Button>
          </div>
        </form>
      </Modal>

      <Modal open={!!splitting} onClose={() => setSplitting(null)} title={`Breakdown: ${splitting?.employee_name ?? ''}`}>
        <form onSubmit={e => { e.preventDefault(); if (splitting) split.mutate(splitting.id) }} className="space-y-4">
          <p className="text-sm text-gray-600">
            Split the approved {Number(splitting?.total_ctc).toLocaleString()} into monthly amounts. If that figure is yearly, or no longer right, create a new package instead.
          </p>
          {amountFields}
          <p className={`text-sm font-semibold ${total === Number(splitting?.total_ctc) ? 'text-green-700' : 'text-red-600'}`}>
            {total.toLocaleString()} of {Number(splitting?.total_ctc).toLocaleString()}
          </p>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setSplitting(null)}>Cancel</Button>
            <Button type="submit" loading={split.isPending} disabled={total !== Number(splitting?.total_ctc)}>Save Breakdown</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
