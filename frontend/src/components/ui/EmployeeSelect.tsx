import { useQuery } from '@tanstack/react-query'
import { Select } from '@/components/ui/Input'
import { useAuth, useHasRole } from '@/context/AuthContext'
import api from '@/lib/api'

const HR = ['HR_MAKER', 'HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN']

interface Row { id: string; employee_number: string; full_name: string }

/** Who a request is for. HR picks anyone; everyone else can only ask for themselves,
 * so for them this shows nothing and their forms start out with their own record. */
export function EmployeeSelect({ value, onChange, disabled }: {
  value: string
  onChange: (id: string) => void
  disabled?: boolean
}) {
  const isHR = useHasRole(...HR)
  const { user } = useAuth()
  const { data } = useQuery<Row[]>({
    queryKey: ['employee-options'],
    queryFn: () => api.get('/core/employees/?page_size=500').then(r => r.data.results),
    enabled: isHR,
  })

  if (!isHR) {
    return user?.employee_id ? null : (
      <p className="text-sm text-red-600">
        Your login isn&apos;t linked to an employee record yet. Please ask HR to link it.
      </p>
    )
  }
  return (
    <Select label="Employee *" value={value} onChange={e => onChange(e.target.value)} required disabled={disabled}>
      <option value="">Select employee…</option>
      {data?.map(e => <option key={e.id} value={e.id}>{e.full_name} ({e.employee_number})</option>)}
    </Select>
  )
}
