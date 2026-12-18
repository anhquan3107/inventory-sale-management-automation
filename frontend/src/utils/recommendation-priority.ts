import type { RecommendationPriority } from '../types/replenishment'

export const recommendationPriorityLabels = {
  evidence_incomplete: { label: 'Evidence incomplete', color: 'default' },
  needs_new_assessment: { label: 'Needs new assessment', color: 'warning' },
  urgent_shortage: { label: 'Urgent shortage', color: 'error' },
  shortage_projected: { label: 'Shortage projected', color: 'warning' },
  excess_stock: { label: 'Excess stock', color: 'info' },
  replenishment: { label: 'Replenishment', color: 'default' },
  no_order_needed: { label: 'No order needed', color: 'default' },
} as const satisfies Record<RecommendationPriority, { label: string; color: string }>
