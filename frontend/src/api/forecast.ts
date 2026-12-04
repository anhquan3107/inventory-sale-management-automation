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
  async generateForecast(productId: number, reviewDate: string, protectionWeeks: number) {
    const { data } = await axios.post<ForecastRun>(FORECAST.GENERATE, {
      product_ids: [productId],
      as_of_date: reviewDate,
      weekly_horizon: protectionWeeks,
    })
    return data.run_id
  },
}
