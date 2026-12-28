import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { AppLayout } from '@/components/layout/AppLayout'
import { Card } from '@/components/ui/Card'
import { Table, Thead, Tbody, Th, Td, Tr } from '@/components/ui/Table'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Modal } from '@/components/ui/Modal'
import { Input, Select, Textarea } from '@/components/ui/Input'
import { Pagination } from '@/components/ui/Pagination'
import { PageSpinner } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { Plus, Search, Pencil, BookOpen } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useHasRole } from '@/context/AuthContext'
import { apiError } from '@/lib/apiError'
import { fmt } from '@/lib/utils'
import api from '@/lib/api'
import toast from 'react-hot-toast'

type Article = { id: string; title: string; slug: string; category: string; content: string; category_name: string; status: string; audience: string; views_count: number; published_at: string | null }
const emptyForm = { title: '', slug: '', category: '', content: '', status: 'DRAFT', audience: 'ALL' }

const AUDIENCES: Record<string, string> = { ALL: 'Everyone', MANAGER: 'Managers and HR', HR: 'HR only', PAYROLL: 'Payroll and HR' }

export default function KnowledgeBase() {
  const qc = useQueryClient()
  const canEdit = useHasRole('HR_MAKER', 'HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<Article | null>(null)
  const [form, setForm] = useState<typeof emptyForm>(emptyForm)
  const [categories, setCategories] = useState<{ id: string; name: string }[]>([])

  const { data, isLoading } = useQuery({
    queryKey: ['knowledge-articles', page, search],
    queryFn: () => api.get('/service-desk/knowledge-articles/', { params: { page, search: search || undefined } }).then(r => r.data),
  })

  function openCreate() {
    setEditing(null)
    setForm(emptyForm)
    api.get('/service-desk/knowledge-categories/?page_size=100').then(r => setCategories(r.data.results || []))
    setModalOpen(true)
  }

  function openEdit(r: Article) {
    setEditing(r)
    setForm({ title: r.title, slug: r.slug, category: r.category, content: r.content, status: r.status, audience: r.audience })
    api.get('/service-desk/knowledge-categories/?page_size=100').then(r2 => setCategories(r2.data.results || []))
    setModalOpen(true)
  }

  function refresh() {
    for (const key of ['knowledge-articles', 'help-guides', 'help-guide']) qc.invalidateQueries({ queryKey: [key] })
  }

  const save = useMutation({
    mutationFn: (body: object) => editing ? api.patch(`/service-desk/knowledge-articles/${editing.id}/`, body) : api.post('/service-desk/knowledge-articles/', body),
    onSuccess: () => { toast.success(editing ? 'Article updated' : 'Article created'); refresh(); setModalOpen(false) },
    onError: err => toast.error(apiError(err, 'Failed to save')),
  })

  const publish = useMutation({
    mutationFn: (id: string) => api.post(`/service-desk/knowledge-articles/${id}/publish/`, {}),
    onSuccess: () => { toast.success('Published'); refresh() },
    onError: err => toast.error(apiError(err, 'Failed to publish')),
  })

  const filtered: Article[] | undefined = data?.results

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    // Links point at the web address, so it stays the same once the article exists.
    const { slug, ...rest } = form
    save.mutate(editing ? rest : { slug, ...rest })
  }

  return (
    <AppLayout title="Knowledge Base">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="relative">
            <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input className="pl-9 pr-3 py-2 border border-gray-300 rounded-lg text-sm w-64 focus:outline-none focus:ring-2 focus:ring-orange-500" placeholder="Search articles..." value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} />
          </div>
          {canEdit && <Button onClick={openCreate}><Plus size={16} /> New Article</Button>}
        </div>
        <Card>
          {isLoading ? <PageSpinner /> : !filtered?.length ? (
            <EmptyState icon={BookOpen} title="No articles" />
          ) : (
            <>
              <Table>
                <Thead><tr><Th>Title</Th><Th>Category</Th><Th>For</Th><Th>Status</Th><Th>Views</Th><Th>Published</Th><Th></Th></tr></Thead>
                <Tbody>
                  {filtered.map((r: Article) => (
                    <Tr key={r.id}>
                      <Td className="font-medium">{r.status === 'PUBLISHED' ? <Link to={`/help/${r.slug}`} className="text-orange-700 hover:underline">{r.title}</Link> : r.title}</Td>
                      <Td className="text-gray-500 text-sm">{r.category_name || '—'}</Td>
                      <Td className="text-gray-500 text-sm">{AUDIENCES[r.audience] ?? r.audience}</Td>
                      <Td><Badge status={r.status} /></Td>
                      <Td>{r.views_count}</Td>
                      <Td>{r.published_at ? fmt(r.published_at) : '—'}</Td>
                      <Td>
                        <div className="flex gap-2 justify-end">
                          {canEdit && <>
                          <button onClick={() => openEdit(r)} title="Edit" className="p-1.5 text-gray-400 hover:text-orange-600 rounded-lg"><Pencil size={15} /></button>
                          {r.status === 'DRAFT' && <button onClick={() => publish.mutate(r.id)} className="text-xs px-2 py-1 bg-green-100 text-green-700 rounded">Publish</button>}
                          </>}
                        </div>
                      </Td>
                    </Tr>
                  ))}
                </Tbody>
              </Table>
              <Pagination count={data.count} page={page} pageSize={20} onPage={setPage} />
            </>
          )}
        </Card>
      </div>
      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? 'Edit Article' : 'New Article'} size="lg">
        <form onSubmit={handleSubmit} className="space-y-4">
          <Input label="Title *" value={form.title} onChange={e => setForm(f => ({ ...f, title: e.target.value, slug: editing ? f.slug : e.target.value.toLowerCase().replace(/\s+/g, '-').replace(/[^a-z0-9-]/g, '').slice(0, 200) }))} required />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Select label="Category *" value={form.category} onChange={e => setForm(f => ({ ...f, category: e.target.value }))} required>
            <option value="">Select category…</option>
            {categories.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <Select label="Who is it for?" value={form.audience} onChange={e => setForm(f => ({ ...f, audience: e.target.value }))}>
            {Object.entries(AUDIENCES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </Select>
          </div>
          <Textarea label="Content *" value={form.content} onChange={e => setForm(f => ({ ...f, content: e.target.value }))} rows={14} required />
          <p className="text-xs text-gray-500">Start a line with <code>## </code> for a heading, <code>1. </code> for steps or <code>- </code> for a list. Use <code>**bold**</code> and <code>[link](/page)</code>.</p>
            <Select label="Status" value={form.status} onChange={e => setForm(f => ({ ...f, status: e.target.value }))}>
              {['DRAFT','PUBLISHED','ARCHIVED'].map(s => <option key={s} value={s}>{s}</option>)}
            </Select>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={save.isPending}>{editing ? 'Save' : 'Create'}</Button>
          </div>
        </form>
      </Modal>
    </AppLayout>
  )
}
