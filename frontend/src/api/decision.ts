import axios from './axios'
import { API_PATHS } from './paths'
import type {
  BatchReportBatch,
  BatchReportDateRange,
  BatchReportOption,
  DecisionRequest,
  ExceptionQuery,
  InventoryExceptionPage,
  InboxRecommendation,
  InboxSort,
  PolicyValues,
  Recommendation,
  RecommendationRequest,
  RecommendationSort,
  ReplenishmentPolicy,
  WeeklyForecast,
} from '../types/replenishment'

import type { TableSort } from '../utils/table-sort'

const { DECISIONS } = API_PATHS

export const decisionApi = {
  async inbox(params: { run_id?: string; status?: string; search: string; limit: number; offset: number } & Partial<TableSort<InboxSort>>, signal: AbortSignal) {
    return (await axios.get<{ items: InboxRecommendation[]; total: number }>(
      DECISIONS.INBOX, { params, signal },
    )).data
  },
  async batchReportOptions(signal: AbortSignal, params?: BatchReportDateRange) {
    return (await axios.get<BatchReportOption[]>(DECISIONS.BATCH_REPORT_OPTIONS, { params, signal })).data
  },
  async batchReport(params: { run_id: string } | BatchReportDateRange, signal: AbortSignal) {
    return (await axios.get<BatchReportBatch[]>(DECISIONS.BATCH_REPORT, { params, signal })).data
  },
  async weeklyForecast(productId: number, runId?: string) {
    return (await axios.get<WeeklyForecast>(DECISIONS.WEEKLY_FORECAST, {
      params: { product_id: productId, run_id: runId },
    })).data
  },
  async m5Stock(productId: number, signal?: AbortSignal) {
    return (await axios.get<{ quantity_on_hand: number }>(DECISIONS.M5_STOCK(productId), { signal })).data.quantity_on_hand
  },
  async policies() {
    return (await axios.get<ReplenishmentPolicy[]>(DECISIONS.POLICIES)).data
  },
  async savePolicy(productId: number, values: PolicyValues) {
    return (await axios.put<ReplenishmentPolicy>(DECISIONS.POLICY(productId), values)).data
  },
  async generateRecommendation(request: Omit<RecommendationRequest, 'mode'>) {
    return (await axios.post<Recommendation>(DECISIONS.GENERATE, request)).data
  },
  async exceptions(params: ExceptionQuery, signal: AbortSignal) {
    return (await axios.get<InventoryExceptionPage>(DECISIONS.EXCEPTIONS, { params, signal })).data
  },
  async recommendations(limit: number, offset: number, sort?: TableSort<RecommendationSort>) {
    return (await axios.get<Recommendation[]>(DECISIONS.RECOMMENDATIONS, {
      params: { limit, offset, ...sort },
    })).data
  },
  async recommendation(id: number) {
    return (await axios.get<Recommendation>(DECISIONS.RECOMMENDATION(id))).data
  },
  async review(id: number, request: DecisionRequest) {
    return (await axios.patch<Recommendation>(DECISIONS.RECOMMENDATION(id), request)).data
  },
}
