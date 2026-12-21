import axiosInstance from '../api/axios'
import { API_PATHS } from '../api/paths'
import type {
  DashboardSummaryResponse,
  CurrentStockResponse,
  RecentSaleItem,
  RevenueTrendItem,
  TopProductItem,
  WeeklyM5Trend,
  WeeklySalesRange,
} from '../types/dashboard'

export const dashboardApi = {
  async weeklySales(productId: number | undefined, runId: string | undefined, range: WeeklySalesRange | undefined,
    groupBy: 'daily' | 'weekly', signal: AbortSignal) {
    return (await axiosInstance.get<WeeklyM5Trend>('/dashboard/weekly-sales', {
      params: { product_id: productId, run_id: runId, group_by: groupBy, ...range }, signal,
    })).data
  },

  getSummary: async (): Promise<DashboardSummaryResponse> => {
    const response = await axiosInstance.get(API_PATHS.DASHBOARD.SUMMARY)
    return response.data
  },

  getRevenueTrend: async (days = 7): Promise<RevenueTrendItem[]> => {
    const response = await axiosInstance.get(API_PATHS.DASHBOARD.REVENUE_TREND, {
      params: { days },
    })
    return response.data
  },

  getTopProducts: async (limit = 5): Promise<TopProductItem[]> => {
    const response = await axiosInstance.get(API_PATHS.DASHBOARD.TOP_PRODUCTS, {
      params: { limit },
    })
    return response.data
  },

  async currentStock(signal: AbortSignal) {
    return (await axiosInstance.get<CurrentStockResponse>(API_PATHS.DASHBOARD.CURRENT_STOCK, { signal })).data
  },

  getRecentSales: async (limit = 5): Promise<RecentSaleItem[]> => {
    const response = await axiosInstance.get(API_PATHS.DASHBOARD.RECENT_SALES, {
      params: { limit },
    })
    return response.data
  },
}
