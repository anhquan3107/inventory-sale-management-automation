import axios from './axios'
import { API_PATHS } from './paths'
import type {
  ForecastRun,
  SalesCoverage,
  SalesCoverageValues,
} from '../types/replenishment'

const { FORECAST } = API_PATHS

export const forecastApi = {
  async coverage() {
    return (await axios.get<SalesCoverage[]>(FORECAST.COVERAGE)).data
  },
  async saveCoverage(productId: number, values: SalesCoverageValues) {
    return (await axios.put<SalesCoverage>(FORECAST.PRODUCT_COVERAGE(productId), {
      ...values,
      confirms_complete_sales: true,
    })).data
  },
  async generateForecast(productIds: number[], reviewDate: string, weeklyHorizon: number) {
    const { data } = await axios.post<ForecastRun & { total_products: number; unavailable_series: number }>(FORECAST.GENERATE, {
      product_ids: productIds,
      as_of_date: reviewDate,
      weekly_horizon: weeklyHorizon,
    })
    return data
  },
}
