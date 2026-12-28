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
import { WorkflowActions, type WorkflowAction } from '@/components/ui/WorkflowActions'
import { useAuth, useHasRole } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'
import toast from 'react-hot-toast'

type PayrollRun = {
  id: string; calendar: string; calendar_display: string
  period_start: string; period_end: string; status: string
  pay_date: string | null; total_gross: string | null
  total_deductions: string | null; total_net: string | null
  employee_count: number
  prepared_by: { id: string; name: string }[]
  calculation_notes: { problems?: string[]; warnings?: string[]; stale?: boolean }
}

const emptyForm = { calendar: '', period_start: '', period_end: '', pay_date: '' }

export default function PayrollRuns() {
  const qc = useQueryClient()
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [form, setForm] = useState(emptyForm)
  const { user } = useAuth()
  const canPrepare = useHasRole('PAYROLL_OFFICER', 'HR_MAKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
  const canApprove = useHasRole('HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
  const [notesFor, setNotesFor] = useState<string | null>(null)
  const [calendars, setCalendars] = useState<{ id: string; name: string }[]>([])

  const { data, isLoading } = useQuery({
    queryKey: ['payroll-runs', page, statusFilter],
    queryFn: () => {
      const params = new URLSearchParams({ page: String(page) })
      if (statusFilter) params.set('status', statusFilter)
      return api.get(`/payroll/payroll-runs/?${params}`).then(r => r.data)
    },
  })

  function openCreate() {
    setForm(emptyForm)
    api.get('/payroll/payroll-calendars/?page_size=100').then(r => setCalendars(r.data.results || []))
    setModalOpen(true)
  }

  const create = useMutation({
    mutationFn: (body: typeof emptyForm) => api.post('/payroll/payroll-runs/', { ...body, pay_date: body.pay_date || null }),
    onSuccess: () => { toast.success('Payroll run created'); qc.invalidateQueries({ queryKey: ['payroll-runs'] }); setModalOpen(false) },
    onError: err => toast.error(apiError(err, 'Failed to create payroll run')),
  })

  const calculate = useMutation({
    mutationFn: (id: string) => api.post<PayrollRun>(`/payroll/payroll-runs/${id}/calculate/`).then(r => r.data),
    onSuccess: run => {
      const { problems = [], warnings = [] } = run.calculation_notes
      if (problems.length) toast.error(problems.length === 1 ? '1 person could not be calculated' : `${problems.length} people could not be calculated`)
      else toast.success(`Payslips calculated: ${run.employee_count}`)
      qc.invalidateQueries({ queryKey: ['payroll-runs'] })
      if (problems.length || warnings.length) setNotesFor(run.id)
    },
    onError: err => toast.error(apiError(err, 'Could not calculate this run')),
  })

  // Whoever prepared a run can't approve it; the server enforces this too.
  const preparedIt = (r: PayrollRun) => r.prepared_by.some(p => p.id === user?.id)
  const preparers = (r: PayrollRun) => r.prepared_by.map(p => p.name).join(', ')
  function handleCalculate(r: PayrollRun) {
    // Easy to miss in a small team, where it could leave nobody able to approve.
    if (canApprove && !preparedIt(r) && !window.confirm("If you calculate this run, you can't approve it: someone else will have to. Continue?")) return
    calculate.mutate(r.id)
  }

  function actionsFor(r: PayrollRun): WorkflowAction[] {
    const period = `${fmt(r.period_start)} to ${fmt(r.period_end)}`
    if (['DRAFT', 'PROCESSING'].includes(r.status)) return canPrepare && r.employee_count
      ? [{ label: 'Lock', action: 'lock_run', confirm: `Lock ${period} for approval? Its figures can't be changed while locked.${canApprove && !preparedIt(r) ? ' Someone else will have to approve it.' : ''}` }] : []
    if (r.status === 'LOCKED') return [
      { label: 'Unlock', action: 'unlock' },
      ...(canApprove && !preparedIt(r) ? [{ label: 'Approve', action: 'approve', tone: 'good' as const, confirm: `Approve ${period}: ${r.employee_count} people, net ${Number(r.total_net).toLocaleString()}? Prepared by ${preparers(r) || 'unknown'}. Staff will see their payslips.` }] : []),
    ]
    if (r.status === 'APPROVED' && canApprove) return [{ label: 'Mark Paid', action: 'mark_paid', tone: 'good', confirm: `Mark ${period} as paid?` }]
    return []
  }

  const notes = data?.results?.find((r: PayrollRun) => r.id === notesFor)?.calculation_notes as PayrollRun['calculation_notes'] | undefined
  const filtered = search
    ? data?.results?.filter((r: PayrollRun) => r.calendar_display?.toLowerCase().includes(search.toLowerCase()))
    : data?.results

  return (
    <AppLayout title="Payroll Runs">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 flex-1">
            <div className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg text-sm w-64 focus:outline-none focus:ring-2 focus:ring-orange-500" placeholder="Search calendar..." value={search} onChange={e => setSearch(e.target.value)} />
            </div>
            <Select value={statusFilter} onChange={e => setStatusFilter(e.target.value)} className="w-40">
              <option value="">All Statuses</option>
              {['DRAFT','PROCESSING','LOCKED','APPROVED','PAID'].map(s => <option key={s} value={s}>{s}</option>)}
            </Select>
          </div>
          <Button onClick={openCreate}><Plus size={16} /> New Run</Button>
        </div>

        <Card>
          {isLoading ? <PageSpinner /> : !filtered?.length ? (
            <EmptyState icon={DollarSign} title="No payroll runs" action={<Button onClick={openCreate}><Plus size={16} />New Run</Button>} />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Calendar</Th><Th>Period Start</Th><Th>Period End</Th><Th>Pay Date</Th><Th>Employees</Th><Th>Gross</Th><Th>Deductions</Th><Th>Net</Th><Th>Status</Th><Th></Th></tr></Thead>
                <Tbody>
                  {filtered.map((r: PayrollRun) => (
                    <Tr key={r.id}>
                      <Td className="font-medium">{r.calendar_display}</Td>
                      <Td>{fmt(r.period_start)}</Td>
                      <Td>{fmt(r.period_end)}</Td>
                      <Td>{r.pay_date ? fmt(r.pay_date) : '—'}</Td>
                      <Td>{r.employee_count}</Td>
                      <Td>{r.total_gross ? Number(r.total_gross).toLocaleString() : '—'}</Td>
                      <Td>{r.total_deductions ? Number(r.total_deductions).toLocaleString() : '—'}</Td>
                      <Td className="font-semibold">{r.total_net ? Number(r.total_net).toLocaleString() : '—'}</Td>
                      <Td>
                        <Badge status={r.status} />
                        {r.status === 'LOCKED' && !!r.prepared_by.length && (
                          <span className="block mt-1 text-xs text-gray-500">
                            {canApprove && preparedIt(r) ? 'You prepared this, so someone else has to approve it' : `Prepared by ${preparers(r)}`}
                          </span>
                        )}
                      </Td>
                      <Td>
                        <div className="flex items-center gap-1 justify-end">
                          {!!(r.calculation_notes.problems?.length || r.calculation_notes.warnings?.length) && (
                            <button onClick={() => setNotesFor(r.id)} className={`text-xs px-2 py-1 rounded whitespace-nowrap ${r.calculation_notes.problems?.length ? 'bg-red-100 text-red-700' : 'bg-yellow-100 text-yellow-700'}`}>
                              {r.calculation_notes.problems?.length ? `${r.calculation_notes.problems.length} to fix` : `${r.calculation_notes.warnings?.length} to check`}
                            </button>
                          )}
                          {canPrepare && ['DRAFT', 'PROCESSING'].includes(r.status) && (
                            <button disabled={calculate.isPending} onClick={() => handleCalculate(r)} className="text-xs px-2 py-1 bg-orange-100 text-orange-700 rounded hover:bg-orange-200 disabled:opacity-50">
                              {r.status === 'DRAFT' ? 'Calculate' : 'Calculate again'}
                            </button>
                          )}
                          <WorkflowActions baseUrl="/payroll/payroll-runs/" id={r.id} queryKey="payroll-runs" actions={actionsFor(r)} />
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

      <Modal open={!!notesFor} onClose={() => setNotesFor(null)} title="Calculation Notes" size="lg">
        <div className="space-y-4 text-sm">
          {!!notes?.problems?.length && (
            <div>
              <p className="font-semibold text-red-700">Not calculated: fix these before locking</p>
              <ul className="mt-1 list-disc pl-5 text-gray-700 space-y-1">{notes.problems.map(p => <li key={p}>{p}</li>)}</ul>
            </div>
          )}
          {!!notes?.warnings?.length && (
            <div>
              <p className="font-semibold text-yellow-700">Please check</p>
              <ul className="mt-1 list-disc pl-5 text-gray-700 space-y-1">{notes.warnings.map(w => <li key={w}>{w}</li>)}</ul>
            </div>
          )}
        </div>
      </Modal>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="New Payroll Run">
        <form onSubmit={e => { e.preventDefault(); create.mutate(form) }} className="space-y-4">
          <Select label="Pay Calendar *" value={form.calendar} onChange={e => setForm(f => ({ ...f, calendar: e.target.value }))} required>
            <option value="">Select calendar…</option>
            {calendars.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input label="Period Start *" type="date" value={form.period_start} onChange={e => setForm(f => ({ ...f, period_start: e.target.value }))} required />
            <Input label="Period End *" type="date" value={form.period_end} onChange={e => setForm(f => ({ ...f, period_end: e.target.value }))} required />
          </div>
          <Input label="Pay Date" type="date" value={form.pay_date} onChange={e => setForm(f => ({ ...f, pay_date: e.target.value }))} />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={create.isPending}>Create Run</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
