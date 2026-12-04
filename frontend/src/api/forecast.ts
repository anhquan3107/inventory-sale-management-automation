import axios from './axios'
import { API_PATHS } from './paths'
import type {
  ForecastAccuracy,
  ForecastPrediction,
  ForecastRun,
  SalesCoverage,
  SalesCoverageValues,
  WeeklyForecast,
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
  async weeklyForecast(productId: number, runId?: string): Promise<WeeklyForecast> {
    const { data } = await axios.get<ForecastRun & { items: ForecastAccuracy[] }>(
      FORECAST.ACCURACY,
      { params: { granularity: 'weekly', run_id: runId } },
    )
    const { data: predictions } = await axios.get<{ items: ForecastPrediction[] }>(
      FORECAST.PREDICTIONS,
      { params: { granularity: 'weekly', run_id: data.run_id, product_id: productId } },
    )
    return {
      run_id: data.run_id,
      generated_at: data.generated_at,
      as_of_date: data.as_of_date,
      accuracy: data.items.find((item) => item.product_id === productId),
      predictions: predictions.items,
    }
  },
}
