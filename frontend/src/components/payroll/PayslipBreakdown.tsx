import { useQuery } from '@tanstack/react-query'
import { Modal } from '@/components/ui/Modal'
import { PageSpinner } from '@/components/ui/Spinner'
import api from '@/lib/api'

interface Line { id: string; name: string; amount: string; kind: 'earning' | 'deduction' | 'employer'; note: string }

export interface PayslipSummary {
  id: string; employee_name: string; payroll_period: string
  gross_pay: string; total_deductions: string; net_pay: string; employer_contributions: string
}

const money = (v: string) => Number(v).toLocaleString('en-MY', { minimumFractionDigits: 2 })

/** What a payslip is made of, line by line. */
export function PayslipBreakdown({ payslip, onClose }: { payslip: PayslipSummary | null; onClose: () => void }) {
  const { data, isLoading } = useQuery<Line[]>({
    queryKey: ['payslip-breakdown', payslip?.id],
    queryFn: () => api.get(`/payroll/payslips/${payslip?.id}/breakdown/`).then(r => r.data),
    enabled: !!payslip,
  })

  function section(title: string, kind: Line['kind'], total: string) {
    const lines = data?.filter(l => l.kind === kind) ?? []
    if (!lines.length) return null
    return (
      <div>
        <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 mb-1">{title}</p>
        {lines.map(l => (
          <div key={l.id} className="flex justify-between gap-4 py-1 text-sm">
            <span className="text-gray-700">{l.name}{l.note && <span className="block text-xs text-gray-400">{l.note}</span>}</span>
            <span className="text-gray-900 tabular-nums">{money(l.amount)}</span>
          </div>
        ))}
        <div className="flex justify-between border-t border-gray-100 pt-1 text-sm font-semibold">
          <span>Total</span><span className="tabular-nums">{money(total)}</span>
        </div>
      </div>
    )
  }

  return (
    <Modal open={!!payslip} onClose={onClose} title={payslip ? `${payslip.employee_name}: ${payslip.payroll_period}` : ''}>
      {!payslip || isLoading ? <PageSpinner /> : (
        <div className="space-y-4">
          {section('Pay', 'earning', payslip.gross_pay)}
          {section('Deductions', 'deduction', payslip.total_deductions)}
          <div className="flex justify-between rounded-lg bg-green-50 px-3 py-2 font-bold text-green-800">
            <span>Net Pay</span><span className="tabular-nums">{money(payslip.net_pay)}</span>
          </div>
          {section('Paid by the company on top', 'employer', payslip.employer_contributions)}
        </div>
      )}
    </Modal>
  )
}
