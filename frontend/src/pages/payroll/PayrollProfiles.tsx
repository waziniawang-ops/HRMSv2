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
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'

interface Profile {
  id: string; employee: string; employee_name: string; employee_number: string
  calendar: string; calendar_display: string; pension_scheme: string
  bank_name: string; bank_account_number: string; bank_code: string; is_active: boolean
}

const SCHEMES: Record<string, string> = {
  SPK: 'SPK',
  TAP_SCP: 'TAP and SCP (deferred SPK)',
  TAP_ONLY: 'TAP only (government pensioner, 50 to 59)',
  NONE: 'None (not a citizen or permanent resident)',
}
const emptyForm = { employee: '', calendar: '', pension_scheme: '', bank_name: '', bank_account_number: '', bank_code: '', is_active: true }

export default function PayrollProfiles() {
  const qc = useQueryClient()
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [editing, setEditing] = useState<Profile | null>(null)
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(emptyForm)
  const set = (values: Partial<typeof emptyForm>) => setForm(f => ({ ...f, ...values }))

  const { data, isLoading } = useQuery<{ count: number; results: Profile[] }>({
    queryKey: ['payroll-profiles', page, search],
    queryFn: () => api.get('/payroll/payroll-employee-profiles/', { params: { page, search: search || undefined } }).then(r => r.data),
  })
  const { data: missing } = useQuery<{ id: string; name: string; employee_number: string }[]>({
    queryKey: ['payroll-profiles', 'missing'],
    queryFn: () => api.get('/payroll/payroll-employee-profiles/missing/').then(r => r.data),
  })
  const { data: calendars } = useQuery<{ id: string; name: string }[]>({
    queryKey: ['payroll-calendar-options'],
    queryFn: () => api.get('/payroll/payroll-calendars/?page_size=100').then(r => r.data.results),
  })

  const save = useMutation({
    mutationFn: () => editing
      ? api.patch(`/payroll/payroll-employee-profiles/${editing.id}/`, form)
      : api.post('/payroll/payroll-employee-profiles/', form),
    onSuccess: () => { toast.success('Payroll profile saved'); qc.invalidateQueries({ queryKey: ['payroll-profiles'] }); setOpen(false) },
    onError: err => toast.error(apiError(err, 'Failed to save the profile')),
  })

  function openNew() {
    setEditing(null)
    setForm({ ...emptyForm, calendar: calendars?.length === 1 ? calendars[0].id : '' })
    setOpen(true)
  }
  function openEdit(p: Profile) {
    setEditing(p)
    setForm({
      employee: p.employee, calendar: p.calendar, pension_scheme: p.pension_scheme, bank_name: p.bank_name,
      bank_account_number: p.bank_account_number, bank_code: p.bank_code, is_active: p.is_active,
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
                      <Td>{p.bank_name}</Td>
                      <Td className="font-mono text-sm">{p.bank_account_number}</Td>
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
