import { isAxiosError } from 'axios'
import axiosInstance from './axios'
import { API_PATHS } from './paths'
import type { ImportBatch, ImportCommitRequest, ImportHistorySort, ImportPage, ImportRow, ImportRowSort } from '../types/imports'

import type { TableSort } from '../utils/table-sort'

const paths = API_PATHS.IMPORTS

export interface M5Store {
  store: string
  items: string[]
  seed_products: number
  orders: number
}

export const importsApi = {
  m5Catalog: async (signal: AbortSignal) =>
    (await axiosInstance.get<M5Store[]>(paths.LIST + '/m5/catalog', { signal })).data,
  previewM5: async (selection: Awaited<ReturnType<typeof import('../utils/m5-import').m5Selection>>) =>
    (await axiosInstance.post<ImportBatch>(paths.LIST + '/m5/preview', selection)).data,
  sources: async (signal: AbortSignal) =>
    (await axiosInstance.get<{ sources: string[] }>(paths.SOURCES, { signal })).data.sources,
  list: async (offset: number, limit: number, signal: AbortSignal, sort?: TableSort<ImportHistorySort>) =>
    (await axiosInstance.get<ImportPage<ImportBatch>>(paths.LIST, { params: { offset, limit, ...sort }, signal })).data,
  detail: async (id: string) =>
    (await axiosInstance.get<ImportBatch>(paths.BY_ID(id))).data,
  rows: async (id: string, offset: number, limit: number, signal: AbortSignal, sort?: TableSort<ImportRowSort>) =>
    (await axiosInstance.get<ImportPage<ImportRow>>(paths.ROWS(id), { params: { offset, limit, ...sort }, signal })).data,
  preview: async (file: File, source: string, mapping: Record<string, string>) => {
    const headers: Record<string, string> = {
      'Content-Type': 'text/csv',
      'X-Import-Source': source,
      // HTTP header values must be encodable as bytes. Preserve Unicode column names in JSON.
      'X-Import-Mapping': JSON.stringify(mapping).replace(/[^\u0020-\u007e]/g,
        (char) => '\\u' + char.charCodeAt(0).toString(16).padStart(4, '0')),
    }
    if (/^[\x20-\x7e]{1,160}$/.test(file.name)) {
      headers['X-Import-Filename'] = file.name
    }
    return (await axiosInstance.post<ImportBatch>(paths.PREVIEW, file, { headers })).data
  },
  commit: async (id: string, request: ImportCommitRequest) =>
    (await axiosInstance.post<ImportBatch>(paths.COMMIT(id), request, { timeout: 120000 })).data,
}

export function importError(error: unknown) {
  if (isAxiosError(error)) {
    const detail = error.response?.data?.detail
    const status = error.response?.status
    if (typeof detail === 'string') return { message: detail, status, code: undefined }
    if (Array.isArray(detail)) {
      const message = detail.map((issue) => issue.msg).filter(Boolean).join(' ')
      if (message) return { message, status, code: undefined }
    }
    if (typeof detail?.message === 'string') return { message: detail.message, status, code: detail.code }
    return { message: error.message, status, code: undefined }
  }
  return { message: 'The import request failed.', status: undefined, code: undefined }
}
