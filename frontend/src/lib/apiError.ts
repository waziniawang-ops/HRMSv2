import { isAxiosError } from 'axios'

/** The server's own explanation of a failed request, or `fallback` if it gave none. */
export function apiError(err: unknown, fallback: string): string {
  const data: unknown = isAxiosError(err) ? err.response?.data : null
  const first = (value: unknown): string | null => {
    if (typeof value === 'string') return value
    if (Array.isArray(value)) return first(value[0])
    if (value && typeof value === 'object') {
      const entry = Object.entries(value)[0]
      const text = entry && first(entry[1])
      if (!text) return null
      return ['detail', 'non_field_errors'].includes(entry[0]) ? text : `${entry[0].replace(/_/g, ' ')}: ${text}`
    }
    return null
  }
  // An HTML error page is not an explanation.
  const text = first(data)
  return text && !text.trimStart().startsWith('<') ? text : fallback
}
