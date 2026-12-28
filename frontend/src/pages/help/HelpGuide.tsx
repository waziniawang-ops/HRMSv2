import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, CircleHelp } from 'lucide-react'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'
import { GuideText } from '@/components/ui/GuideText'
import { PageSpinner } from '@/components/ui/Spinner'
import { fmt } from '@/lib/utils'
import api from '@/lib/api'

interface Guide { id: string; slug: string; title: string; category_name: string; content: string; updated_at: string }

export default function HelpGuide() {
  const { slug } = useParams()
  const { data: guide, isLoading } = useQuery<Guide>({
    queryKey: ['help-guide', slug],
    queryFn: () => api.get(`/help/guides/${encodeURIComponent(slug ?? '')}/`).then(r => r.data),
    retry: false,
  })

  // Counted for HR, to see which guides are used. It doesn't matter if this fails.
  const found = guide?.slug
  useEffect(() => {
    if (found) api.post(`/help/guides/${encodeURIComponent(found)}/viewed/`).catch(() => {})
  }, [found])

  return (
    <AppLayout title="Help">
      <div className="mx-auto max-w-3xl space-y-4">
        <Link to="/help" className="inline-flex items-center gap-1.5 text-sm font-medium text-gray-600 hover:text-orange-700"><ArrowLeft size={16} /> All guides</Link>
        {isLoading ? <PageSpinner /> : !guide ? (
          <EmptyState icon={CircleHelp} title="Guide not found" description="It may have been removed, or it isn't meant for your role." />
        ) : (
          <Card className="px-4 py-6 sm:px-8">
            <p className="text-xs font-medium text-gray-500">{guide.category_name}</p>
            <h2 className="mt-1 mb-5 text-xl font-bold text-gray-900">{guide.title}</h2>
            <GuideText text={guide.content} />
            <p className="mt-8 border-t border-gray-100 pt-4 text-xs text-gray-400">Last updated {fmt(guide.updated_at)}</p>
          </Card>
        )}
      </div>
    </AppLayout>
  )
}
