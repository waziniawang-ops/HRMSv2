import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Briefcase, Clock } from 'lucide-react'
import { PortalLayout } from './PortalLayout'
import { Badge } from '@/components/ui/Badge'
import { Spinner } from '@/components/ui/Spinner'
import { usePortalAuth } from '@/context/PortalAuthContext'
import portalApi from '@/lib/portalApi'
import { fmt } from '@/lib/utils'
import { apiError } from '@/lib/apiError'
import toast from 'react-hot-toast'

interface Application {
  id: string
  job_title: string
  stage: string
  applied_at: string
  updated_at: string
}

interface Offer {
  id: string; offer_number: string; position_display: string; total_package: string
  start_date: string | null; expiry_date: string | null; status: string; offer_letter: string | null
}

const CLOSED = ['HIRED', 'REJECTED', 'WITHDRAWN', 'ONBOARDING']

const STAGE_LABELS: Record<string, string> = {
  APPLIED: 'Application Received',
  UNDER_REVIEW: 'Under Review',
  SHORTLISTED: 'Shortlisted',
  INTERVIEW_SCHEDULED: 'Interview Scheduled',
  INTERVIEW_COMPLETED: 'Interview Completed',
  OFFERED: 'Offer Extended',
  OFFER_ACCEPTED: 'Offer Accepted',
  ONBOARDING: 'Onboarding',
  HIRED: 'Hired',
  REJECTED: 'Not Shortlisted',
  WITHDRAWN: 'Withdrawn',
}

export default function PortalDashboard() {
  const { user } = usePortalAuth()
  const qc = useQueryClient()

  const { data, isLoading } = useQuery<{ count: number; results: Application[] }>({
    queryKey: ['portal-my-apps'],
    queryFn: () => portalApi.get('/recruitment/applications/').then(r => r.data),
  })

  const { data: offers } = useQuery<{ results: Offer[] }>({
    queryKey: ['portal-my-offers'],
    queryFn: () => portalApi.get('/recruitment/offers/').then(r => r.data),
  })

  const act = useMutation({
    mutationFn: ({ url, body }: { url: string; body?: object; done: string }) => portalApi.post(url, body ?? {}),
    onSuccess: (_, { done }) => {
      toast.success(done)
      qc.invalidateQueries({ queryKey: ['portal-my-offers'] })
      qc.invalidateQueries({ queryKey: ['portal-my-apps'] })
    },
    onError: err => toast.error(apiError(err, 'Something went wrong. Please try again.')),
  })

  function accept(o: Offer) {
    if (window.confirm(`Accept the offer for ${o.position_display}?`))
      act.mutate({ url: `/recruitment/offers/${o.id}/accept/`, done: 'Offer accepted. Congratulations!' })
  }
  function decline(o: Offer) {
    const reason = window.prompt(`Decline the offer for ${o.position_display}? You can tell us why:`)
    if (reason !== null)
      act.mutate({ url: `/recruitment/offers/${o.id}/decline/`, body: { reason }, done: 'Offer declined' })
  }
  function withdraw(a: Application) {
    if (window.confirm(`Withdraw your application for ${a.job_title}? This cannot be undone.`))
      act.mutate({ url: `/recruitment/applications/${a.id}/withdraw/`, done: 'Application withdrawn' })
  }

  return (
    <PortalLayout>
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-gray-900">
          Welcome back, {user?.first_name || user?.username}
        </h1>
        <p className="text-gray-500 text-sm mt-1">Track your applications below</p>
      </div>

      {/* Quick links */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-8">
        <Link to="/portal" className="bg-white rounded-xl border border-gray-200 p-4 hover:border-orange-300 hover:shadow-sm transition-all flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-orange-50 flex items-center justify-center">
            <Briefcase size={18} className="text-orange-600" />
          </div>
          <div>
            <p className="text-sm font-semibold text-gray-900">Browse Jobs</p>
            <p className="text-xs text-gray-400">See open vacancies</p>
          </div>
        </Link>
        <Link to="/portal/profile" className="bg-white rounded-xl border border-gray-200 p-4 hover:border-orange-300 hover:shadow-sm transition-all flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-purple-50 flex items-center justify-center">
            <span className="text-purple-600 text-lg font-bold">{(user?.first_name?.[0] || user?.username?.[0] || 'A').toUpperCase()}</span>
          </div>
          <div>
            <p className="text-sm font-semibold text-gray-900">My Profile</p>
            <p className="text-xs text-gray-400">Edit your info</p>
          </div>
        </Link>
        <Link to="/portal/documents" className="bg-white rounded-xl border border-gray-200 p-4 hover:border-orange-300 hover:shadow-sm transition-all flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-green-50 flex items-center justify-center">
            <Briefcase size={18} className="text-green-600" />
          </div>
          <div>
            <p className="text-sm font-semibold text-gray-900">My Documents</p>
            <p className="text-xs text-gray-400">Manage uploads</p>
          </div>
        </Link>
      </div>

      {!!offers?.results?.length && (
        <div className="bg-white rounded-xl border border-gray-200 overflow-hidden mb-8">
          <div className="px-5 py-4 border-b border-gray-100">
            <h2 className="font-semibold text-gray-900">My Offers</h2>
          </div>
          <div className="divide-y divide-gray-100">
            {offers.results.map(o => (
              <div key={o.id} className="px-5 py-4 flex flex-wrap items-center justify-between gap-4">
                <div>
                  <p className="font-medium text-gray-900">{o.position_display}</p>
                  <p className="text-sm text-gray-500 mt-1">
                    Package {Number(o.total_package).toLocaleString('en-MY', { minimumFractionDigits: 2 })}
                    {o.start_date && ` · starts ${fmt(o.start_date)}`}
                    {o.status === 'SENT' && o.expiry_date && ` · reply by ${fmt(o.expiry_date)}`}
                  </p>
                  {o.offer_letter && <a href={o.offer_letter} target="_blank" rel="noreferrer" className="text-sm text-orange-600 hover:underline">Offer letter</a>}
                </div>
                {o.status === 'SENT' ? (
                  <div className="flex gap-2">
                    <button type="button" disabled={act.isPending} onClick={() => accept(o)} className="px-4 py-2 rounded-lg text-sm font-medium bg-green-600 text-white hover:bg-green-700 disabled:opacity-50">Accept</button>
                    <button type="button" disabled={act.isPending} onClick={() => decline(o)} className="px-4 py-2 rounded-lg text-sm font-medium border border-gray-300 text-gray-700 hover:bg-gray-50 disabled:opacity-50">Decline</button>
                  </div>
                ) : <Badge status={o.status} />}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Applications */}
      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="px-5 py-4 border-b border-gray-100">
          <h2 className="font-semibold text-gray-900">My Applications</h2>
        </div>

        {isLoading ? (
          <div className="flex justify-center py-12"><Spinner className="h-6 w-6" /></div>
        ) : !data?.results?.length ? (
          <div className="text-center py-16 text-gray-400">
            <Briefcase size={36} className="mx-auto mb-2 opacity-30" />
            <p className="text-gray-600 font-medium">No applications yet</p>
            <Link to="/portal" className="text-sm text-orange-600 hover:underline mt-1 inline-block">
              Browse open positions →
            </Link>
          </div>
        ) : (
          <div className="divide-y divide-gray-100">
            {data.results.map((app) => (
              <div key={app.id} className="px-5 py-4 flex items-center justify-between gap-4 hover:bg-gray-50 transition-colors">
                <div className="flex-1 min-w-0">
                  <p className="font-medium text-gray-900 truncate">{app.job_title}</p>
                  <div className="flex items-center gap-3 mt-1">
                    <Badge status={app.stage} label={STAGE_LABELS[app.stage] ?? app.stage} />
                    <span className="flex items-center gap-1 text-xs text-gray-400">
                      <Clock size={11} /> Applied {fmt(app.applied_at)}
                    </span>
                  </div>
                </div>
                {!CLOSED.includes(app.stage) && (
                  <button type="button" disabled={act.isPending} onClick={() => withdraw(app)} className="text-xs text-gray-500 hover:text-red-600 hover:underline shrink-0">Withdraw</button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </PortalLayout>
  )
}
