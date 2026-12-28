import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, SlidersHorizontal } from 'lucide-react'
import toast from 'react-hot-toast'
import { AppLayout } from '@/components/layout/AppLayout'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { Input, Select, Textarea } from '@/components/ui/Input'
import { Modal } from '@/components/ui/Modal'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { WorkflowActions } from '@/components/ui/WorkflowActions'
import { useAuth, useHasRole } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import { fmt } from '@/lib/utils'
import api from '@/lib/api'

interface Adjustment { id: string; employee: string; employee_name: string; element_display: string; amount: string; reason: string; status: string }
interface Run { id: string; prepared_by: { id: string }[]; calendar_display: string; period_start: string; period_end: string; status: string }

const OPEN = ['DRAFT', 'PROCESSING']
const emptyForm = { employee: '', element: '', amount: '', reason: '' }

/** One-off amounts for a run: bonuses, back pay, loan repayments. Each needs an HR checker's approval. */
export default function PayrollAdjustments() {
  const qc = useQueryClient()
  const { user } = useAuth()
  const canDecide = useHasRole('HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
  const [page, setPage] = useState(1)
  const [picked, setPicked] = useState('')
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(emptyForm)

  const { data: runs } = useQuery<Run[]>({
    queryKey: ['payroll-runs', 'options'],
    queryFn: () => api.get('/payroll/payroll-runs/?page_size=100').then(r => r.data.results),
  })
  const run = runs?.find(r => r.id === picked) ?? runs?.[0]
  const { data: people } = useQuery<{ employee: string; employee_name: string; employee_number: string }[]>({
    queryKey: ['payroll-profiles', 'options'],
    queryFn: () => api.get('/payroll/payroll-employee-profiles/?page_size=500').then(r => r.data.results),
  })
  const { data: elements } = useQuery<{ id: string; name: string; category: string }[]>({
    queryKey: ['payroll-elements', 'options'],
    queryFn: () => api.get('/payroll/payroll-elements/?is_active=true&page_size=200').then(r => r.data.results),
  })
  const { data, isLoading } = useQuery<{ count: number; results: Adjustment[] }>({
    queryKey: ['payroll-adjustments', run?.id, page],
    queryFn: () => api.get(`/payroll/payroll-adjustments/?payroll_run=${run?.id}&page=${page}`).then(r => r.data),
    enabled: !!run,
  })

  const create = useMutation({
    mutationFn: () => api.post('/payroll/payroll-adjustments/', { ...form, payroll_run: run?.id }),
    onSuccess: () => { toast.success('Adjustment added — it needs approval'); qc.invalidateQueries({ queryKey: ['payroll-adjustments'] }); qc.invalidateQueries({ queryKey: ['payroll-runs'] }); setOpen(false) },
    onError: err => toast.error(apiError(err, 'Failed to add the adjustment')),
  })

  // Whoever prepared the run can't approve anything in it.
  const preparedIt = !!run?.prepared_by.some(p => p.id === user?.id)
  const isOpen = !!run && OPEN.includes(run.status)
  return (
    <AppLayout title="Payroll Adjustments">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Select aria-label="Payroll run" value={run?.id ?? ''} onChange={e => { setPicked(e.target.value); setPage(1) }} className="w-96">
            {runs?.map(r => <option key={r.id} value={r.id}>{r.calendar_display}: {fmt(r.period_start)} to {fmt(r.period_end)} [{r.status}]</option>)}
          </Select>
          <Button disabled={!isOpen} onClick={() => { setForm(emptyForm); setOpen(true) }}><Plus size={16} /> New Adjustment</Button>
        </div>
        {canDecide && isOpen && (
          <p className="text-sm text-gray-500">
            {preparedIt ? 'You helped prepare this run, so someone else has to approve its adjustments.' : "If you add an adjustment, you can't approve this run or its adjustments."}
          </p>
        )}
        <Card>
          {isLoading ? <PageSpinner /> : !data?.results?.length ? (
            <EmptyState icon={SlidersHorizontal} title="No adjustments for this run" description="Add one-off amounts here, such as a bonus, back pay or a loan repayment." />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Employee</Th><Th>For</Th><Th>Amount</Th><Th>Reason</Th><Th>Status</Th><Th></Th></tr></Thead>
                <Tbody>
                  {data.results.map(a => (
                    <Tr key={a.id}>
                      <Td className="font-medium">{a.employee_name}</Td>
                      <Td>{a.element_display}</Td>
                      <Td className="font-semibold">{Number(a.amount).toLocaleString('en-MY', { minimumFractionDigits: 2 })}</Td>
                      <Td className="max-w-xs truncate text-gray-500">{a.reason}</Td>
                      <Td><Badge status={a.status} /></Td>
                      <Td><div className="flex gap-1 justify-end">
                        {canDecide && isOpen && a.status === 'PENDING' && a.employee !== user?.employee_id && !preparedIt && (
                          <WorkflowActions baseUrl="/payroll/payroll-adjustments/" id={a.id} queryKey="payroll-adjustments" actions={[
                            { label: 'Approve', action: 'approve', tone: 'good' },
                            { label: 'Reject', action: 'reject', tone: 'bad', confirm: 'Reject this adjustment?' },
                          ]} />
                        )}
                      </div></Td>
                    </Tr>
                  ))}
                </Tbody>
              </Table>
              <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />
            </>
          )}
        </Card>
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title="New Adjustment">
        <form onSubmit={e => { e.preventDefault(); create.mutate() }} className="space-y-4">
          <Select label="Employee *" required value={form.employee} onChange={e => setForm(f => ({ ...f, employee: e.target.value }))}>
            <option value="">Select employee…</option>
            {people?.map(p => <option key={p.employee} value={p.employee}>{p.employee_name} ({p.employee_number})</option>)}
          </Select>
          <Select label="For *" required value={form.element} onChange={e => setForm(f => ({ ...f, element: e.target.value }))}>
            <option value="">Select element…</option>
            {elements?.map(el => <option key={el.id} value={el.id}>{el.name} ({el.category === 'DEDUCTION' || el.category === 'TAX' ? 'taken from pay' : el.category === 'CONTRIBUTION' ? 'paid by company' : 'added to pay'})</option>)}
          </Select>
          <Input label="Amount *" type="number" step="0.01" required value={form.amount} onChange={e => setForm(f => ({ ...f, amount: e.target.value }))} />
          <Textarea label="Reason *" required value={form.reason} onChange={e => setForm(f => ({ ...f, reason: e.target.value }))} />
          <p className="text-xs text-gray-500">SPK and TAP/SCP are not taken on adjustments.</p>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" loading={create.isPending}>Add</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
