import axios from './axios'

export type OrderStatus = 'draft' | 'ordered' | 'partially_received' | 'received' | 'cancelled'
export interface PurchaseOrder {
  id: number; order_number: string; recommendation_id: number; product_name: string; product_sku: string
  quantity: number; received_quantity: number; outstanding_quantity: number; cancelled_quantity: number
  status: OrderStatus; supplier_name: string | null; expected_on: string | null; ordered_on: string | null
  is_m5_demo: boolean; overdue: boolean; cancellation_reason: string | null
  receipts: { id: number; quantity: number; received_on: string; reference: string; received_by_user_id: number }[]
}
export interface PurchaseCandidate {
  recommendation_id: number; product_name: string; product_sku: string; quantity: number
  decision_date: string; is_m5_demo: boolean; block_reason: string | null
}
interface Page<T> { items: T[]; total: number }
export const purchasingApi = {
  async orders(status: string, offset: number, signal: AbortSignal) {
    return (await axios.get<Page<PurchaseOrder>>('/purchasing/orders', { params: { status: status || undefined, limit: 20, offset }, signal })).data
  },
  async candidates(offset: number, signal: AbortSignal) {
    return (await axios.get<Page<PurchaseCandidate>>('/purchasing/candidates', { params: { limit: 20, offset }, signal })).data
  },
  async draft(id: number) { return (await axios.post<PurchaseOrder>('/purchasing/orders', { recommendation_id: id })).data },
  async order(id: number) { return (await axios.get<PurchaseOrder>(`/purchasing/orders/${id}`)).data },
  async place(id: number, supplier_name: string, expected_on: string) {
    return (await axios.post<PurchaseOrder>(`/purchasing/orders/${id}/place`, { supplier_name, expected_on })).data
  },
  async receive(id: number, request: { request_key: string; quantity: number; received_on: string; reference: string }) {
    return (await axios.post<PurchaseOrder>(`/purchasing/orders/${id}/receipts`, request)).data
  },
  async cancel(id: number, reason: string) {
    return (await axios.post<PurchaseOrder>(`/purchasing/orders/${id}/cancel`, { reason })).data
  },
}
