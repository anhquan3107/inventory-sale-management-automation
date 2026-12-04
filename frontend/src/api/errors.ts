import { isAxiosError } from 'axios'

type ValidationDetail = { loc?: (string | number)[]; msg?: string }

export function apiErrorMessage(error: unknown, fallback: string) {
  if (!isAxiosError<{ detail?: string | ValidationDetail[] }>(error)) return fallback

  const detail = error.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail)) {
    const messages = detail.flatMap(({ loc, msg }) => {
      if (!msg) return []
      const field = loc?.slice(1).join(' ').replaceAll('_', ' ')
      return [field ? `${field}: ${msg}` : msg]
    })
    if (messages.length) return messages.join('. ')
  }
  return fallback
}
