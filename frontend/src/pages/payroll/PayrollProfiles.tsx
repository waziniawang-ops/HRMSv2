import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Search, Users } from 'lucide-react'
import toast from 'react-hot-toast'
import { AppLayout } from '@/components/layout/AppLayout'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { Input, Select } from '@/components/ui/Input'
import { Modal } from '@/components/ui/Modal'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { WorkflowActions, type WorkflowAction } from '@/components/ui/WorkflowActions'
import { useAuth, useHasRole } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'

interface BankChange {
  id: string; bank_name: string; bank_account_number: string; bank_code: string
  requested_by: string; requested_by_name: string; can_approve: boolean
}
interface Profile {
  id: string; employee: string; employee_name: string; employee_number: string
  calendar: string; calendar_display: string; pension_scheme: string
  bank_name: string; bank_account_number: string; bank_code: string; is_active: boolean
  pending_bank_change: BankChange | null
}

const SCHEMES: Record<string, string> = {
  SPK: 'SPK',
  TAP_SCP: 'TAP and SCP (deferred SPK)',
  TAP_ONLY: 'TAP only (government pensioner, 50 to 59)',
  NONE: 'None (not a citizen or permanent resident)',
}
const emptyForm = { employee: '', calendar: '', pension_scheme: '', bank_name: '', bank_account_number: '', bank_code: '', is_active: true }

/** Someone other than the person who entered new bank details approves them. */
function changeActions(p: Profile, change: BankChange, userId: string | undefined, isChecker: boolean): WorkflowAction[] {
  const actions: WorkflowAction[] = []
  if (change.can_approve) {
    actions.push({
      label: 'Approve', action: 'approve', tone: 'good',
      confirm: `Pay ${p.employee_name}'s salary to ${change.bank_name}, account ${change.bank_account_number}? Check the number with them first, by phone or in person.`,
    })
  }
  if (change.requested_by === userId) actions.push({ label: 'Cancel', action: 'cancel', confirm: 'Cancel this change of bank details?' })
  else if (isChecker) actions.push({ label: 'Reject', action: 'reject', tone: 'bad', reasonField: 'comment' })
  return actions
}

export default function PayrollProfiles() {
  const { user } = useAuth()
  const isChecker = useHasRole('HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
  const [waitingOnly, setWaitingOnly] = useState(false)
  const qc = useQueryClient()
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [editing, setEditing] = useState<Profile | null>(null)
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(emptyForm)
  const set = (values: Partial<typeof emptyForm>) => setForm(f => ({ ...f, ...values }))

  const { data, isLoading } = useQuery<{ count: number; results: Profile[] }>({
    queryKey: ['payroll-profiles', page, search, waitingOnly],
    queryFn: () => api.get('/payroll/payroll-employee-profiles/', { params: { page, search: search || undefined, bank_changes__status: waitingOnly ? 'PENDING' : undefined } }).then(r => r.data),
  })
  const { data: missing } = useQuery<{ id: string; name: string; employee_number: string }[]>({
    queryKey: ['payroll-profiles', 'missing'],
    queryFn: () => api.get('/payroll/payroll-employee-profiles/missing/').then(r => r.data),
  })
  const { data: waiting } = useQuery<number>({
    queryKey: ['payroll-profiles', 'waiting'],
    queryFn: () => api.get('/payroll/bank-detail-changes/?status=PENDING').then(r => r.data.count),
  })
  const { data: calendars } = useQuery<{ id: string; name: string }[]>({
    queryKey: ['payroll-calendar-options'],
    queryFn: () => api.get('/payroll/payroll-calendars/?page_size=100').then(r => r.data.results),
  })

  const save = useMutation({
    mutationFn: () => editing
      ? api.patch(`/payroll/payroll-employee-profiles/${editing.id}/`, form)
      : api.post('/payroll/payroll-employee-profiles/', form),
    onSuccess: ({ data: saved }: { data: Profile }) => {
      const change = saved.pending_bank_change
      toast.success(change && change.id !== editing?.pending_bank_change?.id ? 'Saved. Someone else has to approve the new bank details.' : 'Payroll profile saved')
      qc.invalidateQueries({ queryKey: ['payroll-profiles'] })
      setOpen(false)
    },
    onError: err => toast.error(apiError(err, 'Failed to save the profile')),
  })

  function openNew() {
    setEditing(null)
    setForm({ ...emptyForm, calendar: calendars?.length === 1 ? calendars[0].id : '' })
    setOpen(true)
  }
  function openEdit(p: Profile) {
    setEditing(p)
    const bank = p.pending_bank_change ?? p
    setForm({
      employee: p.employee, calendar: p.calendar, pension_scheme: p.pension_scheme, bank_name: bank.bank_name,
      bank_account_number: bank.bank_account_number, bank_code: bank.bank_code, is_active: p.is_active,
    })
    setOpen(true)
  }

  return (
    <AppLayout title="Payroll Profiles">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="relative">
            <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg text-sm w-64 focus:outline-none focus:ring-2 focus:ring-orange-500" placeholder="Search employee..." value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} />
          </div>
          <Button onClick={openNew}><Plus size={16} /> New Profile</Button>
        </div>
        {!!missing?.length && (
          <p className="rounded-lg bg-yellow-50 border border-yellow-200 px-4 py-2 text-sm text-yellow-800">
            {missing.length} current staff have no payroll profile, so they won&apos;t be paid by a payroll run.
          </p>
        )}
        {(!!waiting || waitingOnly) && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-orange-50 border border-orange-200 px-4 py-2 text-sm text-orange-800">
            <span>{waiting ?? 0} {waiting === 1 ? 'change' : 'changes'} of bank details waiting for a second person&apos;s approval.</span>
            <button onClick={() => { setWaitingOnly(w => !w); setPage(1) }} className="font-medium underline">{waitingOnly ? 'Show everyone' : 'Show them'}</button>
          </div>
        )}
        <Card>
          {isLoading ? <PageSpinner /> : !data?.results?.length ? (
            <EmptyState icon={Users} title="No payroll profiles" />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Employee</Th><Th>Calendar</Th><Th>Pension Scheme</Th><Th>Bank</Th><Th>Account</Th><Th>Active</Th><Th></Th></tr></Thead>
                <Tbody>
                  {data.results.map(p => (
                    <Tr key={p.id}>
                      <Td className="font-medium text-gray-900">{p.employee_name} <span className="text-xs text-gray-400">{p.employee_number}</span></Td>
                      <Td>{p.calendar_display}</Td>
                      <Td>{SCHEMES[p.pension_scheme] ?? <span className="font-medium text-red-600">Not chosen</span>}</Td>
                      <Td>{p.bank_name || '—'}</Td>
                      <Td>
                        <span className="font-mono text-sm">{p.bank_account_number || <span className="font-sans text-red-600">None approved</span>}</span>
                        {p.pending_bank_change && (
                          <div className="mt-1 rounded-lg bg-orange-50 border border-orange-200 px-3 py-2 text-xs text-orange-800 max-w-xs">
                            <p>Waiting for approval: <span className="font-semibold">{p.pending_bank_change.bank_name} <span className="font-mono">{p.pending_bank_change.bank_account_number}</span></span>{p.pending_bank_change.bank_code && ` (${p.pending_bank_change.bank_code})`}</p>
                            <p className="mt-0.5">Entered by {p.pending_bank_change.requested_by === user?.id ? 'you, so someone else has to approve it' : p.pending_bank_change.requested_by_name || 'a removed user'}</p>
                            <div className="flex gap-2 mt-1.5 empty:hidden">
                              <WorkflowActions baseUrl="/payroll/bank-detail-changes/" id={p.pending_bank_change.id} queryKey="payroll-profiles" actions={changeActions(p, p.pending_bank_change, user?.id, isChecker)} />
                            </div>
                          </div>
                        )}
                      </Td>
                      <Td>{p.is_active ? 'Yes' : 'No'}</Td>
                      <Td><button onClick={() => openEdit(p)} className="p-1.5 text-gray-400 hover:text-orange-600 hover:bg-orange-50 rounded-lg" title="Edit"><Pencil size={15} /></button></Td>
                    </Tr>
                  ))}
                </Tbody>
              </Table>
              <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />
            </>
          )}
        </Card>
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title={editing ? editing.employee_name : 'New Payroll Profile'}>
        <form onSubmit={e => { e.preventDefault(); save.mutate() }} className="space-y-4">
          {!editing && (
            <Select label="Employee *" required value={form.employee} onChange={e => set({ employee: e.target.value })}>
              <option value="">Select employee…</option>
              {missing?.map(m => <option key={m.id} value={m.id}>{m.name} ({m.employee_number})</option>)}
            </Select>
          )}
          <Select label="Pay Calendar *" required value={form.calendar} onChange={e => set({ calendar: e.target.value })}>
            <option value="">Select calendar…</option>
            {calendars?.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <Select label="Pension Scheme *" required value={form.pension_scheme} onChange={e => set({ pension_scheme: e.target.value })}>
            <option value="">Select…</option>
            {Object.entries(SCHEMES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </Select>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input label="Bank *" required value={form.bank_name} onChange={e => set({ bank_name: e.target.value })} />
            <Input label="Bank Code" value={form.bank_code} onChange={e => set({ bank_code: e.target.value })} />
          </div>
          <Input label="Account Number *" required value={form.bank_account_number} onChange={e => set({ bank_account_number: e.target.value })} />
          <p className="text-xs text-gray-500">
            {editing?.pending_bank_change ? 'These bank details are waiting for approval. ' : ''}Someone else has to approve new bank details. Until then, {editing?.bank_account_number ? 'the current account stays in use' : 'no account is used'}.
          </p>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.is_active} onChange={e => set({ is_active: e.target.checked })} /> Include in payroll runs
          </label>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" loading={save.isPending}>Save</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
