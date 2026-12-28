import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Calendar, CalendarPlus, Pencil, Search } from 'lucide-react'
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
import { useAuth } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'

interface Balance {
  id: string; employee: string; employee_name: string; employee_number: string
  leave_type_name: string; year: number
  entitled_days: string; carried_forward: string; opening_used_days: string
  used_days: string; pending_days: string; available_days: string
}

const THIS_YEAR = new Date().getFullYear()
const FIELDS = [
  { name: 'entitled_days', label: 'Entitled Days', hint: '' },
  { name: 'carried_forward', label: 'Carried Over', hint: 'Days brought over from last year.' },
  { name: 'opening_used_days', label: 'Taken Outside HRMS', hint: 'Days taken this year that have no leave request here.' },
] as const
type Form = Record<(typeof FIELDS)[number]['name'], string>

export default function LeaveBalances() {
  const qc = useQueryClient()
  const { user } = useAuth()
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [year, setYear] = useState(THIS_YEAR)
  const [editing, setEditing] = useState<Balance | null>(null)
  const [form, setForm] = useState<Form>({ entitled_days: '', carried_forward: '', opening_used_days: '' })

  const { data, isLoading } = useQuery<{ count: number; results: Balance[] }>({
    queryKey: ['leave-balances', page, search, year],
    queryFn: () => api.get('/workforce/leave-balances/', {
      params: { page, year, search: search || undefined, ordering: 'employee__person__legal_name,leave_type__name' },
    }).then(r => r.data),
  })

  const setUp = useMutation({
    mutationFn: () => api.post('/workforce/leave-balances/set_up_year/', { year }).then(r => r.data),
    onSuccess: (r: { created: number; updated: number }) => {
      toast.success(r.created || r.updated ? `${r.created} balances added, ${r.updated} given carried-over days` : 'Everything was already set up')
      qc.invalidateQueries({ queryKey: ['leave-balances'] })
    },
    onError: err => toast.error(apiError(err, 'Could not set up the year')),
  })
  const save = useMutation({
    mutationFn: (id: string) => api.patch(`/workforce/leave-balances/${id}/`, form),
    onSuccess: () => { toast.success('Balance updated'); qc.invalidateQueries({ queryKey: ['leave-balances'] }); setEditing(null) },
    onError: err => toast.error(apiError(err, 'Could not update the balance')),
  })

  function handleSetUp() {
    const carry = year > THIS_YEAR ? `\n\nUnused ${THIS_YEAR} days are not carried over yet. Run this again in ${year} to add them.` : ''
    if (window.confirm(`Set up ${year} leave balances for all current staff? Missing balances are added from the leave types and policies, with unused days from last year. Entitlements already entered are kept.${carry}`)) setUp.mutate()
  }
  function openEdit(b: Balance) {
    setForm({ entitled_days: b.entitled_days, carried_forward: b.carried_forward, opening_used_days: b.opening_used_days })
    setEditing(b)
  }

  return (
    <AppLayout title="Leave Balances">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 flex-1">
            <div className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg text-sm w-64 focus:outline-none focus:ring-2 focus:ring-orange-500" placeholder="Search employee..." value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} />
            </div>
            <Select aria-label="Year" value={year} onChange={e => { setYear(Number(e.target.value)); setPage(1) }} className="w-28">
              {[THIS_YEAR + 1, THIS_YEAR, THIS_YEAR - 1].map(y => <option key={y} value={y}>{y}</option>)}
            </Select>
          </div>
          {year >= THIS_YEAR && <Button onClick={handleSetUp} loading={setUp.isPending}><CalendarPlus size={16} /> Set Up {year}</Button>}
        </div>

        <Card>
          {isLoading ? <PageSpinner /> : !data?.results?.length ? (
            <EmptyState icon={Calendar} title={`No leave balances for ${year}`} />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Employee</Th><Th>Leave Type</Th><Th>Entitled</Th><Th>Carried Over</Th><Th>Used</Th><Th>Waiting</Th><Th>Left</Th><Th></Th></tr></Thead>
                <Tbody>
                  {data.results.map(b => (
                    <Tr key={b.id}>
                      <Td className="font-medium text-gray-900">{b.employee_name} <span className="text-xs text-gray-400">{b.employee_number}</span></Td>
                      <Td>{b.leave_type_name}</Td>
                      <Td>{Number(b.entitled_days)}</Td>
                      <Td>{Number(b.carried_forward)}</Td>
                      <Td>{Number(b.used_days)}</Td>
                      <Td>{Number(b.pending_days)}</Td>
                      <Td className={`font-semibold ${Number(b.available_days) < 0 ? 'text-red-600' : 'text-gray-900'}`}>{Number(b.available_days)}</Td>
                      <Td>{b.employee !== user?.employee_id && (
                        <button onClick={() => openEdit(b)} className="p-1.5 text-gray-400 hover:text-orange-600 hover:bg-orange-50 rounded-lg transition-colors" title="Edit"><Pencil size={15} /></button>
                      )}</Td>
                    </Tr>
                  ))}
                </Tbody>
              </Table>
              <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />
            </>
          )}
        </Card>
      </div>

      <Modal open={!!editing} onClose={() => setEditing(null)} title={editing ? `${editing.employee_name} — ${editing.leave_type_name} ${editing.year}` : ''}>
        <form onSubmit={e => { e.preventDefault(); if (editing) save.mutate(editing.id) }} className="space-y-4">
          {FIELDS.map(f => (
            <div key={f.name}>
              <Input label={f.label} type="number" min="0" step="0.5" required value={form[f.name]} onChange={e => setForm(v => ({ ...v, [f.name]: e.target.value }))} />
              {f.hint && <p className="mt-1 text-xs text-gray-500">{f.hint}</p>}
            </div>
          ))}
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setEditing(null)}>Cancel</Button>
            <Button type="submit" loading={save.isPending}>Save Changes</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
