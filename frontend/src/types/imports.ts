export interface ImportIssue {
  code: string
  message: string
  row: number | null
  field: string | null
  warning: boolean
}

export interface ImportLine {
  classification?: string
  wm_yr_wk?: number
  invoice_no: string
  sku: string
  product_id: number
  quantity: number
  unit_price: string
  line_total: string
  order_date: string
  sales_channel: string
  source_line_id: string | null
}

export interface ImportRow {
  row_number: number
  normalized: ImportLine | null
  issues: ImportIssue[]
  sales_order_id: number | null
}

export interface CoverageConfirmation {
  product_id: number
  observed_from: string
  observed_through: string
  product_tracked_from: string
  confirms_complete_sales: true
  confirms_product_tracked: true
  assumptions: string
}

export interface ImportCommitRequest {
  request_key: string
  coverage: CoverageConfirmation[]
}

export interface CoverageSnapshot {
  observed_from: string
  observed_through: string
  dataset_version: string
  source: string
  configuration: Record<string, unknown>
}

export interface ImportBatch {
  id: string
  source_system: string
  file_name: string | null
  file_sha256: string
  parser_version: number
  mapping: Record<string, string>
  status: 'ready' | 'blocked' | 'committed'
  uploaded_by_user_id: number
  created_at: string
  expires_at: string
  committed_at: string | null
  committed_by_user_id: number | null
  report: {
    m5?: { store: string; items: number; first: string; last: string; new_days: number }
    headers: string[]
    row_count: number
    valid_row_count: number
    eligible_invoice_count: number
    invoice_breakdown: { new: number; duplicate: number; conflicting: number } | null
    error_count: number
    warning_count: number
    issues: ImportIssue[]
  }
  commit_summary: {
    imported_invoices: number
    duplicate_invoices: number
    imported_items: number
    imported_total: string
  } | null
  coverage_changes: {
    product_id: number
    previous: CoverageSnapshot | null
    current: CoverageSnapshot
  }[]
}

export interface ImportPage<T> {
  items: T[]
  next_offset: number | null
}

export type ImportHistorySort = 'uploaded' | 'file' | 'source' | 'status' | 'rows'
export type ImportRowSort = 'row' | 'invoice' | 'sku' | 'quantity' | 'price' | 'date' | 'channel' | 'issues' | 'order'
