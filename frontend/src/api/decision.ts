import axios from './axios'
import { API_PATHS } from './paths'
import type {
  DecisionRequest,
  ExceptionQuery,
  InventoryExceptionPage,
  PolicyValues,
  Recommendation,
  RecommendationRequest,
  ReplenishmentPolicy,
  WeeklyForecast,
} from '../types/replenishment'

const { DECISIONS } = API_PATHS

export const decisionApi = {
  async inbox(params: { mode: 'live' | 'simulation'; status?: string; search: string; limit: number; offset: number }, signal: AbortSignal) {
    return (await axios.get<{ items: (Recommendation & { product_name: string; product_sku: string })[]; total: number }>(
      DECISIONS.INBOX, { params, signal },
    )).data
  },
  async weeklyForecast(productId: number, runId?: string) {
    return (await axios.get<WeeklyForecast>(DECISIONS.WEEKLY_FORECAST, {
      params: { product_id: productId, run_id: runId },
    })).data
  },
  async policies() {
    return (await axios.get<ReplenishmentPolicy[]>(DECISIONS.POLICIES)).data
  },
  async savePolicy(productId: number, values: PolicyValues) {
    return (await axios.put<ReplenishmentPolicy>(DECISIONS.POLICY(productId), values)).data
  },
  async generateRecommendation(request: RecommendationRequest) {
    return (await axios.post<Recommendation>(DECISIONS.GENERATE, request)).data
  },
  async exceptions(params: ExceptionQuery, signal: AbortSignal) {
    return (await axios.get<InventoryExceptionPage>(DECISIONS.EXCEPTIONS, { params, signal })).data
  },
  async recommendations(limit: number, offset: number) {
    return (await axios.get<Recommendation[]>(DECISIONS.RECOMMENDATIONS, {
      params: { limit, offset },
    })).data
  },
  async recommendation(id: number) {
    return (await axios.get<Recommendation>(DECISIONS.RECOMMENDATION(id))).data
  },
  async review(id: number, request: DecisionRequest) {
    return (await axios.patch<Recommendation>(DECISIONS.RECOMMENDATION(id), request)).data
  },
}
