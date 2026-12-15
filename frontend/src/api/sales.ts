import axiosInstance from '../api/axios'
import { API_PATHS } from '../api/paths'
import type {
  CreateSaleRequest,
  CreateSaleResponse,
  ListSalesParams,
  SaleDetailRead,
  SalesPage,
} from '../types/sales'

export const salesApi = {
  create: async (data: CreateSaleRequest): Promise<CreateSaleResponse> => {
    const response = await axiosInstance.post(API_PATHS.SALES.CREATE, data)
    return response.data
  },

  listPage: async (params: ListSalesParams, signal: AbortSignal): Promise<SalesPage> => {
    const response = await axiosInstance.get<SalesPage>(API_PATHS.SALES.PAGE, { params, signal })
    return response.data
  },

  getById: async (orderId: number): Promise<SaleDetailRead> => {
    const response = await axiosInstance.get(API_PATHS.SALES.BY_ID(orderId))
    return response.data
  },
}
