import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { FileText } from 'lucide-react'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { Button } from '@/components/ui/Button'
import { PayslipBreakdown, type PayslipSummary } from '@/components/payroll/PayslipBreakdown'
import { fmt } from '@/lib/utils'
import api from '@/lib/api'

interface Payslip extends PayslipSummary {
  payslip_date: string
  basic_pay: string; total_allowances: string
}

const money = (v: string) => Number(v).toLocaleString('en-MY', { minimumFractionDigits: 2 })

export default function MyPayslips() {
  const [page, setPage] = useState(1)
  const [viewing, setViewing] = useState<PayslipSummary | null>(null)
  const { data, isLoading } = useQuery<{ count: number; results: Payslip[] }>({
    queryKey: ['my-payslips', page],
    queryFn: () => api.get(`/payroll/payslips/my_payslips/?page=${page}`).then(r => r.data),
  })

  return (
    <AppLayout title="My Payslips">
      <Card>
        {isLoading ? <PageSpinner /> : !data?.results?.length ? (
          <EmptyState icon={FileText} title="No payslips yet" description="A payslip appears here once its payroll run is approved." />
        ) : (
          <>
            <Table>
              <Thead><tr><Th>Period</Th><Th>Date</Th><Th>Basic</Th><Th>Allowances</Th><Th>Gross</Th><Th>Deductions</Th><Th>Net Pay</Th><Th></Th></tr></Thead>
              <Tbody>
                {data.results.map(p => (
                  <Tr key={p.id}>
                    <Td className="font-medium">{p.payroll_period}</Td>
                    <Td>{fmt(p.payslip_date)}</Td>
                    <Td>{money(p.basic_pay)}</Td>
                    <Td>{money(p.total_allowances)}</Td>
                    <Td>{money(p.gross_pay)}</Td>
                    <Td className="text-red-600">{money(p.total_deductions)}</Td>
                    <Td className="font-bold text-green-700">{money(p.net_pay)}</Td>
                    <Td><Button size="sm" variant="secondary" onClick={() => setViewing(p)}>Details</Button></Td>
                  </Tr>
                ))}
              </Tbody>
            </Table>
            <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />
          </>
        )}
      </Card>
      <PayslipBreakdown payslip={viewing} onClose={() => setViewing(null)} />
    </AppLayout>
  )
}
