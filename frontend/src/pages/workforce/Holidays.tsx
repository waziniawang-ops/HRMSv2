import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarDays, Pencil, Plus, Trash2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { AppLayout } from '@/components/layout/AppLayout'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { Input, Select } from '@/components/ui/Input'
import { Modal } from '@/components/ui/Modal'
import { PageSpinner } from '@/components/ui/Spinner'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { useHasRole } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import { fmt } from '@/lib/utils'
import api from '@/lib/api'

interface Holiday { id: string; date: string; name: string; holiday_type: string }

const URL = '/workforce/holiday-entries/'
const THIS_YEAR = new Date().getFullYear()
const TYPES: Record<string, string> = {
  PUBLIC: 'Public holiday',
  COMPANY: 'Company holiday',
  RESTRICTED: 'Optional holiday (normal overtime rates)',
}
const DEFAULT_WEEK = ['FULL', 'FULL', 'FULL', 'FULL', 'FULL', 'OFF', 'REST']
const emptyForm = { date: '', name: '', holiday_type: 'PUBLIC' }

// Dates are handled as UTC midnight, so the viewer's time zone can't shift the day.
const asDate = (day: string) => new Date(`${day}T00:00:00Z`)
const dayName = (day: string) => asDate(day).toLocaleDateString('en-GB', { weekday: 'long', timeZone: 'UTC' })

/** The next working day after a holiday that falls on the rest day, or null if it doesn't. */
function replacementDay(day: string, week: string[], taken: Set<string>): string | null {
  const kind = (d: Date) => week[(d.getUTCDay() + 6) % 7]
  const next = asDate(day)
  if (!day || Number.isNaN(next.getTime()) || kind(next) !== 'REST') return null
  for (let i = 0; i < 14; i++) {
    next.setUTCDate(next.getUTCDate() + 1)
    const text = next.toISOString().slice(0, 10)
    if (['FULL', 'HALF'].includes(kind(next)) && !taken.has(text)) return text
  }
  return null
}

export default function Holidays() {
  const qc = useQueryClient()
  const canEdit = useHasRole('HR_MAKER', 'HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
  const [year, setYear] = useState(THIS_YEAR)
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<Holiday | null>(null)
  const [form, setForm] = useState(emptyForm)
  const [addReplacement, setAddReplacement] = useState(true)

  const { data: holidays, isLoading } = useQuery<Holiday[]>({
    queryKey: ['holidays', year],
    queryFn: () => api.get(URL, { params: { calendar__year: year, page_size: 200 } }).then(r => r.data.results),
  })
  const { data: week } = useQuery<string[]>({
    queryKey: ['work-week', 'days'],
    queryFn: () => api.get('/core/work-week/').then(r => r.data.days),
    enabled: canEdit,
  })
  const replacement = !editing && form.holiday_type === 'PUBLIC'
    ? replacementDay(form.date, week ?? DEFAULT_WEEK, new Set(holidays?.map(h => h.date))) : null

  const { data: onLeave } = useQuery<{ id: string; employee_name: string; leave_type_name: string; start_date: string; end_date: string; days_requested: string }[]>({
    queryKey: ['leave-requests', 'on-day', form.date],
    queryFn: () => api.get(`${URL}leave_on_day/`, { params: { date: form.date } }).then(r => r.data),
    enabled: open && canEdit && !!form.date && form.date !== editing?.date && form.holiday_type !== 'RESTRICTED',
  })

  const refresh = () => qc.invalidateQueries({ queryKey: ['holidays'] })
  const save = useMutation({
    mutationFn: async () => {
      if (editing) return api.patch(`${URL}${editing.id}/`, form)
      await api.post(URL, form)
      if (replacement && addReplacement) await api.post(URL, { ...form, date: replacement, name: `${form.name} (replacement day)` })
    },
    onSuccess: () => { toast.success('Holiday saved'); setYear(Number(form.date.slice(0, 4))); setOpen(false) },
    onError: err => toast.error(apiError(err, 'Could not save the holiday')),
    onSettled: refresh,
  })
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`${URL}${id}/`),
    onSuccess: () => { toast.success('Holiday removed'); refresh() },
    onError: err => toast.error(apiError(err, 'Could not remove the holiday')),
  })

  function openForm(holiday: Holiday | null) {
    setEditing(holiday)
    setForm(holiday ? { date: holiday.date, name: holiday.name, holiday_type: holiday.holiday_type } : emptyForm)
    setAddReplacement(true)
    setOpen(true)
  }

  return (
    <AppLayout title="Public Holidays">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Select aria-label="Year" value={year} onChange={e => setYear(Number(e.target.value))} className="w-32">
            {[...new Set([year, ...[-1, 0, 1, 2].map(n => THIS_YEAR + n)])].sort().map(y => <option key={y} value={y}>{y}</option>)}
          </Select>
          {canEdit && <Button onClick={() => openForm(null)}><Plus size={16} /> Add Holiday</Button>}
        </div>
        {canEdit && (
          <p className="text-sm text-gray-500">
            Payroll pays holiday rates for approved overtime on these days. If you change a holiday in a month that is still being
            prepared, that run must be calculated again. Locked and approved runs keep their figures.
          </p>
        )}
        <Card>
          {isLoading ? <PageSpinner /> : !holidays?.length ? (
            <EmptyState icon={CalendarDays} title={`No holidays for ${year}`} description={canEdit ? 'Add them from the list the government publishes each year.' : undefined} />
          ) : (
            <Table>
              <Thead><tr><Th>Date</Th><Th>Day</Th><Th>Holiday</Th><Th>Type</Th><Th></Th></tr></Thead>
              <Tbody>
                {holidays.map(h => (
                  <Tr key={h.id}>
                    <Td className="font-medium text-gray-900">{fmt(h.date)}</Td>
                    <Td>{dayName(h.date)}</Td>
                    <Td>{h.name}</Td>
                    <Td>{TYPES[h.holiday_type]}</Td>
                    <Td>{canEdit && (
                      <div className="flex items-center gap-2 justify-end">
                        <button onClick={() => openForm(h)} className="p-1.5 text-gray-400 hover:text-orange-600 hover:bg-orange-50 rounded-lg transition-colors" title="Edit"><Pencil size={15} /></button>
                        <button onClick={() => { if (window.confirm(`Remove ${h.name} on ${fmt(h.date)}?`)) remove.mutate(h.id) }} className="p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 rounded-lg transition-colors" title="Delete"><Trash2 size={15} /></button>
                      </div>
                    )}</Td>
                  </Tr>
                ))}
              </Tbody>
            </Table>
          )}
        </Card>
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title={editing ? 'Edit Holiday' : 'Add Holiday'}>
        <form onSubmit={e => { e.preventDefault(); save.mutate() }} className="space-y-4">
          <Input label="Date *" type="date" required value={form.date} onChange={e => setForm(f => ({ ...f, date: e.target.value }))} />
          <Input label="Name *" required value={form.name} onChange={e => setForm(f => ({ ...f, name: e.target.value }))} placeholder="National Day" />
          <Select label="Type" value={form.holiday_type} onChange={e => setForm(f => ({ ...f, holiday_type: e.target.value }))}>
            {Object.entries(TYPES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </Select>
          {replacement && (
            <label className="flex items-start gap-2 rounded-lg bg-yellow-50 border border-yellow-200 px-3 py-2 text-sm text-yellow-900">
              <input type="checkbox" className="mt-1" checked={addReplacement} onChange={e => setAddReplacement(e.target.checked)} />
              <span>This falls on the rest day, so the next working day is a paid holiday too. Also add {dayName(replacement)}, {fmt(replacement)}.</span>
            </label>
          )}
          {form.date !== editing?.date && !!onLeave?.length && (
            <div className="rounded-lg bg-yellow-50 border border-yellow-200 px-3 py-2 text-sm text-yellow-900">
              <p>These staff already have leave covering this day. Their days are not recounted, so please check them:</p>
              <ul className="mt-1 list-disc pl-5 max-h-32 overflow-y-auto">
                {onLeave.map(l => <li key={l.id}>{l.employee_name}: {l.leave_type_name}, {fmt(l.start_date)} to {fmt(l.end_date)}, {Number(l.days_requested)} days</li>)}
              </ul>
            </div>
          )}
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" loading={save.isPending}>Save</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
