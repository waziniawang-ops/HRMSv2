import { useMutation, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import api from '@/lib/api'
import { apiError } from '@/lib/apiError'

export interface WorkflowAction {
  label: string
  /** The endpoint's last path segment, e.g. `submit_for_approval`. */
  action: string
  tone?: 'neutral' | 'good' | 'bad'
  /** Asks for a reason and sends it under this field name; an empty reason cancels. */
  reasonField?: string
  confirm?: string
}

const tones = {
  neutral: 'bg-blue-100 text-blue-700 hover:bg-blue-200',
  good: 'bg-green-100 text-green-700 hover:bg-green-200',
  bad: 'bg-red-100 text-red-700 hover:bg-red-200',
}

/** Buttons that move a record through its approval. Status can't be edited directly. */
export function WorkflowActions({ baseUrl, id, queryKey, actions }: {
  baseUrl: string
  id: string
  queryKey: string
  actions: WorkflowAction[]
}) {
  const qc = useQueryClient()
  const run = useMutation({
    mutationFn: ({ action, body }: { action: WorkflowAction; body: object }) =>
      api.post(`${baseUrl}${id}/${action.action}/`, body),
    onSuccess: (_, { action }) => {
      toast.success(`${action.label}: done`)
      qc.invalidateQueries({ queryKey: [queryKey] })
    },
    onError: (err, { action }) => toast.error(apiError(err, `${action.label} failed`)),
  })

  function handle(action: WorkflowAction) {
    if (action.confirm && !window.confirm(action.confirm)) return
    const body: Record<string, string> = {}
    if (action.reasonField) {
      const reason = window.prompt(`${action.label} — please give a reason:`)?.trim()
      if (!reason) return
      body[action.reasonField] = reason
    }
    run.mutate({ action, body })
  }

  return (
    <>
      {actions.map(a => (
        <button
          key={a.action}
          type="button"
          disabled={run.isPending}
          onClick={() => handle(a)}
          className={`text-xs px-2 py-1 rounded whitespace-nowrap disabled:opacity-50 ${tones[a.tone ?? 'neutral']}`}
        >
          {a.label}
        </button>
      ))}
    </>
  )
}
