import type { ImportBatch } from '../../types/imports'

export function importStatus(batch: ImportBatch) {
  if (batch.status !== 'ready' || !batch.report.m5) return batch.status
  return batch.report.m5.new_days === 0 ? 'Already imported' : 'Ready to import'
}
