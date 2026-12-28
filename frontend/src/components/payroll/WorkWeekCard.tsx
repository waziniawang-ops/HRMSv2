import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { Settings2 } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import { Select } from '@/components/ui/Input'
import { apiError } from '@/lib/apiError'
import api from '@/lib/api'

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

/** The normal working week. Payroll counts working days with it. */
export function WorkWeekCard({ canEdit }: { canEdit: boolean }) {
  const qc = useQueryClient()
  const [changed, setChanged] = useState<string[] | null>(null)
  const { data } = useQuery<{ days: string[] }>({
    queryKey: ['work-week'],
    queryFn: () => api.get('/payroll/work-week/').then(r => r.data),
    retry: false, // refused when the plan has no payroll
  })
  const save = useMutation({
    mutationFn: (days: string[]) => api.put('/payroll/work-week/', { days }),
    onSuccess: () => { toast.success('Work week updated'); qc.invalidateQueries({ queryKey: ['work-week'] }); setChanged(null) },
    onError: err => toast.error(apiError(err, 'Failed to update the work week')),
  })
  if (!data) return null
  const days = changed ?? data.days

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2"><Settings2 size={18} className="text-orange-600" /><CardTitle>Work Week</CardTitle></div>
      </CardHeader>
      <CardContent className="space-y-5 pb-6">
        <p className="text-xs text-gray-400">
          Payroll uses this to work out part-month pay, unpaid leave and overtime on the rest day. Set it before the first payroll run.
        </p>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {DAYS.map((name, i) => (
            <Select key={name} label={name} value={days[i]} disabled={!canEdit} onChange={e => setChanged(days.map((d, n) => (n === i ? e.target.value : d)))}>
              <option value="FULL">Full day</option>
              <option value="HALF">Half day</option>
              <option value="OFF">Off</option>
              <option value="REST">Rest day</option>
            </Select>
          ))}
        </div>
        {canEdit && <div className="flex justify-end"><Button onClick={() => save.mutate(days)} disabled={!changed} loading={save.isPending}>Save</Button></div>}
      </CardContent>
    </Card>
  )
}
