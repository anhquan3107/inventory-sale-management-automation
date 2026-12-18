export const API_PATHS = {
  AUTH: {
    LOGIN: '/auth/login',
    ME: '/auth/me',
    CHANGE_PASSWORD: '/auth/change-password',
  },
  PRODUCTS: {
    LIST: '/products/',
    CREATE: '/products/',
    BY_ID: (productId: number) => `/products/${productId}`,
  },
  INVENTORY: {
    LIST: '/inventory/',
    INIT: '/inventory/init',
    ADJUST: '/inventory/adjust',
    BY_PRODUCT: (productId: number) => `/inventory/${productId}`,
  },
  INVENTORY_LOG: {
    LIST: '/inventory/logs',
  },
  SALES: {
    CREATE: '/sales/',
    PAGE: '/sales/page',
    BY_ID: (orderId: number) => `/sales/${orderId}`,
  },
  IMPORTS: {
    LIST: '/imports',
    SOURCES: '/imports/sources',
    PREVIEW: '/imports/preview',
    BY_ID: (batchId: string) => `/imports/${batchId}`,
    ROWS: (batchId: string) => `/imports/${batchId}/rows`,
    COMMIT: (batchId: string) => `/imports/${batchId}/commit`,
  },
  DASHBOARD: {
    SUMMARY: '/dashboard/summary',
    REVENUE_TREND: '/dashboard/revenue-trend',
    TOP_PRODUCTS: '/dashboard/top-products',
    CURRENT_STOCK: '/dashboard/current-stock',
    RECENT_SALES: '/dashboard/recent-sales',
  },
  FORECAST: {
    GENERATE: '/forecast/generate',
    COVERAGE: '/forecast/coverage',
    PRODUCT_COVERAGE: (productId: number) => `/forecast/coverage/${productId}`,
  },
  DECISIONS: {
    INBOX: '/decisions/inbox',
    BATCH_REPORT: '/decisions/batch-report',
    BATCH_REPORT_OPTIONS: '/decisions/batch-report/batches',
    WEEKLY_FORECAST: '/decisions/weekly-forecast',
    POLICIES: '/decisions/policies',
    POLICY: (productId: number) => `/decisions/policies/${productId}`,
    GENERATE: '/decisions/generate',
    M5_STOCK: (id: number) => `/decisions/m5-stock/${id}`,
    EXCEPTIONS: '/decisions/exceptions',
    RECOMMENDATIONS: '/decisions/recommendations',
    RECOMMENDATION: (id: number) => `/decisions/recommendations/${id}`,
  },
}
