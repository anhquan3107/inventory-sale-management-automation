export interface DashboardSummaryResponse {
  revenue_today: string
  revenue_month: string
  orders_today: number
  low_stock_count: number
}

export interface RevenueTrendItem {
  date: string
  revenue: string
}

export interface TopProductItem {
  product_id: number
  product_name: string
  total_quantity_sold: number
}

export interface StockItem {
  product_id: number
  product_name: string
  current_stock: number
}

export interface CurrentStockResponse {
  low_stock_threshold: number
  items: StockItem[]
}

export interface RecentSaleItem {
  sale_id: number
  total_amount: string
  sales_channel: string
  created_at: string
}

export interface WeeklySalesRange {
  date_from: string
  date_to: string
}

export interface WeeklyM5Trend {
  products: { id: number; name: string }[]
  runs: { id: string; date: string; has_recommendations: boolean }[]
  weeks: {
    week: string
    actual: number | null
    m5_units: number | null
    recorded_units: number | null
    forecast: number | null
    forecast_lower: number | null
    forecast_upper: number | null
  }[]
  outstanding_units: number
}
