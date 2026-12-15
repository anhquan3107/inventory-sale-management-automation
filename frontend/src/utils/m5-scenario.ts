import type { SalesCoverage } from '../types/replenishment'

export const m5StockDate = '2016-05-16'

export function hasM5StockCoverage(coverage?: SalesCoverage) {
  return coverage?.source === 'm5' && coverage.configuration.store_id === 'CA_1'
}
