const numberFormatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 })
const dayFormatter = new Intl.DateTimeFormat(undefined, {
  year: 'numeric',
  month: 'short',
  day: 'numeric',
  timeZone: 'UTC',
})
const timestampFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeStyle: 'short',
})

const models: Record<string, string> = {
  naive: 'Naive',
  moving_average: 'Moving average',
  exponential_smoothing: 'Exponential smoothing',
  xgboost: 'XGBoost',
  xgboost_price: 'XGBoost + price',
  unavailable: 'Unavailable',
}

export const todayUtc = () => new Date().toISOString().slice(0, 10)
export const dateAtUtc = (day: string) => new Date(`${day}T00:00:00Z`)

export function addDays(day: string, days: number) {
  const date = dateAtUtc(day)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

export function lastMonday(day: string) {
  return addDays(day, -((dateAtUtc(day).getUTCDay() + 6) % 7))
}

export const isMonday = (day: string) => dateAtUtc(day).getUTCDay() === 1
export function formatDay(day: string) {
  const date = dateAtUtc(day)
  return Number.isNaN(date.getTime()) ? '—' : dayFormatter.format(date)
}
export const formatTimestamp = (value: string) => timestampFormatter.format(new Date(value))
export const formatQuantity = (value: number | string) => numberFormatter.format(Number(value))
export const modelLabel = (model: string) => models[model] ?? model.replaceAll('_', ' ')
export const weekLabel = (value: number) => `${value} ${value === 1 ? 'week' : 'weeks'}`

export function integerInRange(value: string, min: number, max = Number.MAX_SAFE_INTEGER) {
  const number = Number(value)
  return /^\d+$/.test(value.trim()) && Number.isSafeInteger(number) && number >= min && number <= max
}
