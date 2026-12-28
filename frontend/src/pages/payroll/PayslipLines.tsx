import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import type { AxiosError } from 'axios'
import { useHasRole } from '@/context/AuthContext'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { Input, Select } from '@/components/ui/Input'
import { PageSpinner } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { Plus, Trash2, Receipt, Copy } from 'lucide-react'
import { fmt } from '@/lib/utils'
import api from '@/lib/api'
import toast from 'react-hot-toast'

type PayrollRun = { id: string; calendar_display: string; period_start: string; period_end: string; status: string }
type Employee = { employee: string; employee_number: string; employee_name: string }
type PayrollElement = { id: string; code: string; name: string; category: string }
type Line = {
  id: string; payroll_run: string; employee: string; employee_name: string
  element: string; element_display: string; element_category: string
  amount: string; taxable_amount: string; is_deduction: boolean
  source: 'MANUAL' | 'CALCULATED' | 'ADJUSTMENT'; note: string
}
const SOURCES = { MANUAL: 'By hand', CALCULATED: 'Calculated', ADJUSTMENT: 'Adjustment' }

const emptyForm = { employee: '', element: '', amount: '', taxable_amount: '', is_deduction: false }

export default function PayslipLines() {
  const mayApprove = useHasRole('HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
  const qc = useQueryClient()
  const [runId, setRunId] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [form, setForm] = useState(emptyForm)
  const [copyModalOpen, setCopyModalOpen] = useState(false)
  const [sourceRunId, setSourceRunId] = useState('')

  const { data: runsData } = useQuery({
    queryKey: ['payroll-runs-for-lines'],
    queryFn: () => api.get('/payroll/payroll-runs/?page_size=100').then(r => r.data),
  })
  const runs: PayrollRun[] = runsData?.results || []
  const effectiveRunId = runId || runs[0]?.id || ''
  const isOpen = ['DRAFT', 'PROCESSING'].includes(runs.find(r => r.id === effectiveRunId)?.status ?? '')

  const { data: employeesData } = useQuery({
    queryKey: ['payroll-profiles', 'options'],
    queryFn: () => api.get('/payroll/payroll-employee-profiles/?page_size=500').then(r => r.data.results),
  })
  const employees: Employee[] = employeesData || []

  const { data: elementsData } = useQuery({
    queryKey: ['elements-for-lines'],
    queryFn: () => api.get('/payroll/payroll-elements/?page_size=200').then(r => r.data),
  })
  const elements: PayrollElement[] = elementsData?.results || []

  const { data: linesData, isLoading } = useQuery({
    queryKey: ['payslip-lines', effectiveRunId],
    queryFn: () => api.get(`/payroll/payslip-lines/?payroll_run=${effectiveRunId}&page_size=500`).then(r => r.data),
    enabled: !!effectiveRunId,
  })
  const lines: Line[] = linesData?.results || []

  function openCreate() {
    setForm(emptyForm)
    setModalOpen(true)
  }

  function errorDetail(e: unknown, fallback: string) {
    const data = (e as AxiosError<Record<string, unknown>>)?.response?.data
    if (!data) return fallback
    const detail = data.detail
    if (typeof detail === 'string') return detail
    const firstField = Object.values(data)[0]
    if (Array.isArray(firstField) && typeof firstField[0] === 'string') return firstField[0]
    return fallback
  }

  const create = useMutation({
    mutationFn: (body: typeof emptyForm) => api.post('/payroll/payslip-lines/', {
      ...body,
      payroll_run: effectiveRunId,
      taxable_amount: body.taxable_amount || 0,
    }),
    onSuccess: () => { toast.success('Line added'); qc.invalidateQueries({ queryKey: ['payslip-lines', effectiveRunId] }); setModalOpen(false) },
    onError: (e: unknown) => toast.error(errorDetail(e, 'Failed to add line')),
  })

  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/payroll/payslip-lines/${id}/`),
    onSuccess: () => { toast.success('Deleted'); qc.invalidateQueries({ queryKey: ['payslip-lines', effectiveRunId] }) },
    onError: () => toast.error('Cannot delete line'),
  })

  const otherRuns = runs.filter(r => r.id !== effectiveRunId)

  function openCopyModal() {
    setSourceRunId(otherRuns[0]?.id || '')
    setCopyModalOpen(true)
  }

  const copyLines = useMutation({
    mutationFn: () => api.post(`/payroll/payroll-runs/${effectiveRunId}/copy_payslip_lines_from/`, { source_run: sourceRunId }),
    onSuccess: (r) => {
      const { copied, skipped } = r.data
      toast.success(`Copied ${copied} line${copied === 1 ? '' : 's'}${skipped ? ` (${skipped} skipped — employee/element already has a line)` : ''}`)
      qc.invalidateQueries({ queryKey: ['payslip-lines', effectiveRunId] })
      setCopyModalOpen(false)
    },
    onError: (e: unknown) => toast.error(errorDetail(e, 'Failed to copy payslip lines')),
  })

  const selectedElement = elements.find(e => e.id === form.element)
  const totalGross = lines.filter(l => ['BASIC', 'ALLOWANCE'].includes(l.element_category) && !l.is_deduction).reduce((s, l) => s + Number(l.amount), 0)
  const totalDeductions = lines.filter(l => l.is_deduction || ['DEDUCTION', 'TAX'].includes(l.element_category)).reduce((s, l) => s + Number(l.amount), 0)

  return (
    <AppLayout title="Payslip Lines">
      <div className="space-y-4">
        {isOpen && mayApprove && <p className="text-sm text-gray-500">If you add, change or remove a line, you can&apos;t approve this run.</p>}
        <Card>
          <div className="p-4 flex flex-wrap items-center gap-3 justify-between">
            <Select value={effectiveRunId} onChange={e => setRunId(e.target.value)} className="w-80">
              {runs.map(r => (
                <option key={r.id} value={r.id}>
                  {r.calendar_display} — {fmt(r.period_start)} to {fmt(r.period_end)} [{r.status}]
                </option>
              ))}
            </Select>
            <div className="flex items-center gap-2">
              <Button variant="secondary" onClick={openCopyModal} disabled={!isOpen || !otherRuns.length}>
                <Copy size={16} /> Copy from Previous Run
              </Button>
              <Button onClick={openCreate} disabled={!isOpen}><Plus size={16} /> Add Line</Button>
            </div>
          </div>
        </Card>

        {lines.length > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Card>
              <div className="p-4">
                <p className="text-xs text-gray-500 uppercase tracking-wide">Gross (Basic + Allowances)</p>
                <p className="text-xl font-bold text-gray-900 mt-1">{totalGross.toLocaleString(undefined, { minimumFractionDigits: 2 })}</p>
              </div>
            </Card>
            <Card>
              <div className="p-4">
                <p className="text-xs text-gray-500 uppercase tracking-wide">Total Deductions</p>
                <p className="text-xl font-bold text-gray-900 mt-1">{totalDeductions.toLocaleString(undefined, { minimumFractionDigits: 2 })}</p>
              </div>
            </Card>
          </div>
        )}

        <Card>
          {isLoading ? <PageSpinner /> : !lines.length ? (
            <EmptyState
              icon={Receipt}
              title="No payslip lines for this run"
              description="Use Calculate on the Payroll Runs page to fill this in. Add a line here only for something the calculation doesn't cover, then calculate again."
              action={
                <div className="flex items-center gap-2">
                  {isOpen && !!otherRuns.length && (
                    <Button variant="secondary" onClick={openCopyModal}><Copy size={16} />Copy from Previous Run</Button>
                  )}
                  <Button onClick={openCreate} disabled={!isOpen}><Plus size={16} />Add Line</Button>
                </div>
              }
            />
          ) : (
            <Table>
              <Thead><tr><Th>Employee</Th><Th>Element</Th><Th>Category</Th><Th>Amount</Th><Th>Deduction</Th><Th>Source</Th><Th></Th></tr></Thead>
              <Tbody>
                {lines.map(l => (
                  <Tr key={l.id}>
                    <Td className="font-medium">{l.employee_name}</Td>
                    <Td>{l.element_display}{l.note && <span className="block text-xs text-gray-400">{l.note}</span>}</Td>
                    <Td><span className="text-xs bg-orange-50 text-orange-700 px-2 py-0.5 rounded">{l.element_category}</span></Td>
                    <Td className="font-semibold">{Number(l.amount).toLocaleString(undefined, { minimumFractionDigits: 2 })}</Td>
                    <Td>{l.is_deduction ? '✓' : '—'}</Td>
                    <Td className="text-xs text-gray-500">{SOURCES[l.source]}</Td>
                    <Td>
                      {isOpen && l.source !== 'ADJUSTMENT' && <button onClick={() => window.confirm('Delete this line?') && remove.mutate(l.id)} className="p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 rounded-lg">
                        <Trash2 size={15} />
                      </button>}
                    </Td>
                  </Tr>
                ))}
              </Tbody>
            </Table>
          )}
        </Card>
      </div>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Add Payslip Line">
        <form onSubmit={e => { e.preventDefault(); create.mutate(form) }} className="space-y-4">
          <Select label="Employee *" value={form.employee} onChange={e => setForm(f => ({ ...f, employee: e.target.value }))} required>
            <option value="">Select employee…</option>
            {employees.map(emp => <option key={emp.employee} value={emp.employee}>{emp.employee_number} — {emp.employee_name}</option>)}
          </Select>
          <Select
            label="Element *"
            value={form.element}
            onChange={e => {
              const el = elements.find(x => x.id === e.target.value)
              setForm(f => ({ ...f, element: e.target.value, is_deduction: el?.category === 'DEDUCTION' }))
            }}
            required
          >
            <option value="">Select element…</option>
            {elements.map(el => <option key={el.id} value={el.id}>{el.code} — {el.name} ({el.category})</option>)}
          </Select>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input label="Amount *" type="number" step="0.01" value={form.amount} onChange={e => setForm(f => ({ ...f, amount: e.target.value }))} required />
            <Input label="Taxable Amount" type="number" step="0.01" placeholder="defaults to 0" value={form.taxable_amount} onChange={e => setForm(f => ({ ...f, taxable_amount: e.target.value }))} />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.is_deduction} onChange={e => setForm(f => ({ ...f, is_deduction: e.target.checked }))} /> Is Deduction
          </label>
          {selectedElement && (selectedElement.category === 'TAX' || selectedElement.category === 'CONTRIBUTION') && (
            <p className="text-xs text-gray-500">Tax is always taken from net pay. Contributions are what the company pays on top, unless you tick &quot;Is Deduction&quot;.</p>
          )}
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={create.isPending}>Add Line</Button>
          </div>
        </form>
      </Modal>

      <Modal open={copyModalOpen} onClose={() => setCopyModalOpen(false)} title="Copy Payslip Lines from Previous Run">
        <div className="space-y-4">
          <p className="text-sm text-gray-500">
            Copies the lines entered by hand in the selected run into the current run. Calculated lines are left out, because each month is worked out afresh.
            Employees who already have a line for a given element in this run are skipped, so it's safe to run more than once.
          </p>
          <Select label="Copy From *" value={sourceRunId} onChange={e => setSourceRunId(e.target.value)}>
            {otherRuns.map(r => (
              <option key={r.id} value={r.id}>
                {r.calendar_display} — {fmt(r.period_start)} to {fmt(r.period_end)} [{r.status}]
              </option>
            ))}
          </Select>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setCopyModalOpen(false)}>Cancel</Button>
            <Button onClick={() => copyLines.mutate()} loading={copyLines.isPending} disabled={!sourceRunId}>
              <Copy size={16} /> Copy Lines
            </Button>
          </div>
        </div>
      </Modal>
    </AppLayout>
  )
}
