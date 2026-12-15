import axiosInstance from '../api/axios'
import { API_PATHS } from '../api/paths'
import type {
  DashboardSummaryResponse,
  CurrentStockResponse,
  RecentSaleItem,
  RevenueTrendItem,
  TopProductItem,
  WeeklyM5Trend,
} from '../types/dashboard'

export const dashboardApi = {
  async m5WeeklyTrend(productId: number | undefined, runId: string | undefined, signal: AbortSignal) {
    return (await axiosInstance.get<WeeklyM5Trend>('/dashboard/m5-weekly-trend', {
      params: { product_id: productId, run_id: runId }, signal,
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
