import axios from './axios'
import type { TableSort } from '../utils/table-sort'

export type SalesGranularity = 'daily' | 'weekly' | 'monthly'
export interface HistoricalProduct {
  product_id: number
  product_name: string
  product_sku: string
  store_id: string | null
  item_id: string | null
  dataset_version: string
  observed_from: string
  observed_through: string
  daily_records: number
}
export type HistorySort = 'period' | 'product' | 'quantity' | 'observed_days' | 'coverage'

export interface HistoryQuery extends Partial<TableSort<HistorySort>> {
  product_id?: number
  date_from?: string
  date_to?: string
  granularity: SalesGranularity
  limit: number
  offset: number
}
export interface HistoricalSalesPage {
  source: string
  granularity: SalesGranularity
  summary: {
    total_units: number
    daily_records: number
    products: number
    calendar_days: number
    observed_from: string | null
    observed_through: string | null
  }
  total: number
  items: {
    product_id: number
    product_name: string
    product_sku: string
    period_start: string
    period_end: string
    quantity: number
    observed_days: number
    observed_from: string
    observed_through: string
    is_partial: boolean
  }[]
}
export const historicalSalesApi = {
  products: async () => (await axios.get<HistoricalProduct[]>('/historical-sales/products')).data,
  list: async (params: HistoryQuery) => (await axios.get<HistoricalSalesPage>('/historical-sales', { params })).data,
}
