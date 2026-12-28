import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ClipboardList, Pencil, Plus, Trash2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { AppLayout } from '@/components/layout/AppLayout'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { Input, Select } from '@/components/ui/Input'
import { Modal } from '@/components/ui/Modal'
import { PageSpinner } from '@/components/ui/Spinner'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'

interface Policy {
  id: string; leave_type: string; leave_type_name: string
  grade: string | null; grade_display: string | null; employment_type: string; gender: string
  days_entitled: string; max_carry_forward: string; min_service_months: number
  is_active: boolean; people: number
}
interface LeaveType { id: string; name: string; days_per_year: string; carry_forward: boolean; max_carry_days: string }

const URL = '/workforce/leave-policies/'
const EMPLOYMENT: Record<string, string> = { FULL_TIME: 'Full time', PART_TIME: 'Part time', CONTRACT: 'Contract', INTERN: 'Intern' }
const GENDERS: Record<string, string> = { MALE: 'Men', FEMALE: 'Women' }
const emptyForm = {
  leave_type: '', grade: '', employment_type: '', gender: '',
  days_entitled: '', max_carry_forward: '0', min_service_months: '0', is_active: true,
}

function audience(p: Policy) {
  const who = [p.grade_display, EMPLOYMENT[p.employment_type], GENDERS[p.gender]].filter(Boolean).join(', ') || 'Everyone'
  return p.min_service_months ? `${who}, after ${p.min_service_months} months` : who
}

export default function LeavePolicies() {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<Policy | null>(null)
  const [form, setForm] = useState(emptyForm)
  const set = (values: Partial<typeof emptyForm>) => setForm(f => ({ ...f, ...values }))

  const { data: policies, isLoading } = useQuery<Policy[]>({
    queryKey: ['leave-policies'],
    queryFn: () => api.get(URL, { params: { page_size: 500, ordering: 'leave_type__name,min_service_months' } }).then(r => r.data.results),
  })
  const { data: types } = useQuery<LeaveType[]>({
    queryKey: ['leave-types', 'options'],
    queryFn: () => api.get('/workforce/leave-types/?page_size=200').then(r => r.data.results),
  })
  const { data: grades } = useQuery<{ id: string; grade_name: string }[]>({
    queryKey: ['grades', 'options'],
    queryFn: () => api.get('/core/grades/?page_size=200').then(r => r.data.results),
  })
  const type = types?.find(t => t.id === form.leave_type)

  const save = useMutation({
    mutationFn: () => {
      const body = { ...form, grade: form.grade || null }
      return editing ? api.patch(`${URL}${editing.id}/`, body) : api.post(URL, body)
    },
    onSuccess: () => { toast.success('Leave policy saved'); qc.invalidateQueries({ queryKey: ['leave-policies'] }); setOpen(false) },
    onError: err => toast.error(apiError(err, 'Could not save the policy')),
  })
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`${URL}${id}/`),
    onSuccess: () => { toast.success('Leave policy removed'); qc.invalidateQueries({ queryKey: ['leave-policies'] }) },
    onError: err => toast.error(apiError(err, 'Could not remove the policy')),
  })

  function openForm(p: Policy | null) {
    setEditing(p)
    setForm(p ? {
      leave_type: p.leave_type, grade: p.grade ?? '', employment_type: p.employment_type, gender: p.gender,
      days_entitled: p.days_entitled, max_carry_forward: p.max_carry_forward,
      min_service_months: String(p.min_service_months), is_active: p.is_active,
    } : emptyForm)
    setOpen(true)
  }

  return (
    <AppLayout title="Leave Policies">
      <div className="space-y-4">
        <div className="flex items-start justify-between gap-6">
          <div className="text-sm text-gray-500 space-y-1">
            <p>Use a policy when some staff get different days from the leave type, for example by grade or length of service.</p>
            <p>The most specific policy applies, then the one with the longest service. Staff no policy covers get the leave type&apos;s own days.</p>
            <p>Changes apply to balances opened from now on. Balances that already exist stay as they are; edit those in Leave Balances.</p>
          </div>
          <Button className="shrink-0" onClick={() => openForm(null)}><Plus size={16} /> Add Policy</Button>
        </div>
        <Card>
          {isLoading ? <PageSpinner /> : !policies?.length ? (
            <EmptyState icon={ClipboardList} title="No leave policies" description="Everyone gets the days set on each leave type." />
          ) : (
            <Table>
              <Thead><tr><Th>Leave Type</Th><Th>For</Th><Th>Days a Year</Th><Th>Most Carried Over</Th><Th>Staff Now</Th><Th>Active</Th><Th></Th></tr></Thead>
              <Tbody>
                {policies.map(p => (
                  <Tr key={p.id}>
                    <Td className="font-medium text-gray-900">{p.leave_type_name}</Td>
                    <Td>{audience(p)}</Td>
                    <Td className="font-semibold">{Number(p.days_entitled)}</Td>
                    <Td>{Number(p.max_carry_forward) || 'Same as leave type'}</Td>
                    <Td>{p.people}</Td>
                    <Td><Badge status={p.is_active ? 'ACTIVE' : 'DRAFT'} label={p.is_active ? 'Active' : 'Inactive'} /></Td>
                    <Td>
                      <div className="flex items-center gap-2 justify-end">
                        <button onClick={() => openForm(p)} className="p-1.5 text-gray-400 hover:text-orange-600 hover:bg-orange-50 rounded-lg transition-colors" title="Edit"><Pencil size={15} /></button>
                        <button onClick={() => { if (window.confirm(`Remove the ${p.leave_type_name} policy for ${audience(p)}?`)) remove.mutate(p.id) }} className="p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 rounded-lg transition-colors" title="Delete"><Trash2 size={15} /></button>
                      </div>
                    </Td>
                  </Tr>
                ))}
              </Tbody>
            </Table>
          )}
        </Card>
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title={editing ? 'Edit Leave Policy' : 'Add Leave Policy'}>
        <form onSubmit={e => { e.preventDefault(); save.mutate() }} className="space-y-4">
          <Select label="Leave Type *" required value={form.leave_type} onChange={e => set({ leave_type: e.target.value })}>
            <option value="">Select…</option>
            {types?.map(t => <option key={t.id} value={t.id}>{t.name} ({Number(t.days_per_year)} days)</option>)}
          </Select>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <Select label="Grade" value={form.grade} onChange={e => set({ grade: e.target.value })}>
              <option value="">Any</option>
              {grades?.map(g => <option key={g.id} value={g.id}>{g.grade_name}</option>)}
            </Select>
            <Select label="Employment" value={form.employment_type} onChange={e => set({ employment_type: e.target.value })}>
              <option value="">Any</option>
              {Object.entries(EMPLOYMENT).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </Select>
            <Select label="Gender" value={form.gender} onChange={e => set({ gender: e.target.value })}>
              <option value="">Any</option>
              {Object.entries(GENDERS).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </Select>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <Input label="Days a Year *" type="number" min="0" max="366" step="0.5" required value={form.days_entitled} onChange={e => set({ days_entitled: e.target.value })} />
            <Input label="Months of Service" type="number" min="0" required value={form.min_service_months} onChange={e => set({ min_service_months: e.target.value })} />
            <Input label="Most Carried Over" type="number" min="0" max="366" step="0.5" required value={form.max_carry_forward} onChange={e => set({ max_carry_forward: e.target.value })} />
          </div>
          {type && Number(form.max_carry_forward) === 0 && (
            <p className="text-xs text-gray-500">
              With 0, the leave type&apos;s own rule applies: {type.carry_forward ? `up to ${Number(type.max_carry_days)} days carry over` : 'nothing carries over'}.
            </p>
          )}
          {(form.gender || Number(form.min_service_months) > 0) && (
            <p className="rounded-lg bg-yellow-50 border border-yellow-200 px-3 py-2 text-sm text-yellow-900">
              Staff left out by gender or length of service get 0 days of this leave, unless another policy covers them.
            </p>
          )}
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.is_active} onChange={e => set({ is_active: e.target.checked })} /> Active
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
