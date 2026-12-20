import SortableHeader from '../components/SortableHeader'
import { useEffect, useState } from 'react'
import {
  Alert, Button, Chip, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, Typography,
} from '@mui/material'
import { importError, importsApi, type M5Store } from '../api/imports'
import { ImportUpload } from '../components/imports/ImportUpload'
import { ImportReview } from '../components/imports/ImportReview'
import { importPanel } from '../components/imports/importPanel'
import { importStatus } from '../components/imports/importStatus'
import { useAuth } from '../hooks/use-auth'
import type { ImportBatch, ImportCommitRequest, ImportHistorySort, ImportPage } from '../types/imports'

import { nextSort, type TableSort } from '../utils/table-sort'

const historyPageSize = 15

export default function Imports() {
  const { user } = useAuth()
  if (user?.role !== 'admin') return <Alert severity='error'>An administrator account is required.</Alert>
  return <ImportsWorkspace key={user.id} />
}

function ImportsWorkspace() {
  const [stores, setStores] = useState<M5Store[]>([])
  const [batch, setBatch] = useState<ImportBatch | null>(null)
  const [busy, setBusy] = useState(false)
  const [opening, setOpening] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [history, setHistory] = useState<ImportPage<ImportBatch> | null>(null)
  const [historyError, setHistoryError] = useState('')
  const [offset, setOffset] = useState(0)
  const [sort, setSort] = useState<TableSort<ImportHistorySort>>()
  const [refresh, setRefresh] = useState(0)
  const [retries, setRetries] = useState<Record<string, ImportCommitRequest | null>>({})

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([importsApi.m5Catalog(controller.signal), importsApi.list(offset, historyPageSize, controller.signal, sort)]).then(([catalog, page]) => {
      if (controller.signal.aborted) return
      setStores(catalog)
      setHistory(page)
      setHistoryError('')
    }).catch((err) => {
      if (!controller.signal.aborted) setHistoryError(importError(err).message)
    })
    return () => controller.abort()
  }, [offset, refresh, sort])

  function showResult(result: ImportBatch) {
    setBatch(result)
    setOffset(0)
    setDetailError('')
    setRefresh((value) => value + 1)
  }

  function changeHistoryPage(next: number) {
    setHistory(null)
    setHistoryError('')
    setOffset(next)
  }

  const sortHeaders = {
    sort,
    onSort: (column: ImportHistorySort) => {
      setSort((current) => nextSort(current, column))
      changeHistoryPage(0)
    },
  }

  async function openBatch(id: string) {
    if (id === batch?.id || busy || opening) return
    setOpening(true)
    setDetailError('')
    try {
      setBatch(await importsApi.detail(id))
    } catch (err) {
      setDetailError(importError(err).message)
    } finally {
      setOpening(false)
    }
  }

  return (
    <Stack spacing={3}>
      <Paper elevation={0} sx={{ ...importPanel, background: 'linear-gradient(180deg, #ffffff 0%, #fbfbfb 100%)' }}>
        <Typography variant='h5' sx={{ mb: 0.5 }}>Historical Sales Imports</Typography>
        <Typography variant='body2' color='text.secondary'>
          Upload sales from a known source and review the invoices before committing them.
        </Typography>
      </Paper>
      <ImportUpload stores={stores} disabled={busy || opening} onBusy={setBusy} onPreview={showResult}
        onDraftChange={() => { setBatch(null); setDetailError('') }} />
      {batch && <ImportReview key={batch.id} batch={batch} disabled={busy || opening}
        retry={retries[batch.id] ?? null}
        onRetry={(request) => setRetries((current) => ({ ...current, [batch.id]: request }))}
        onBusy={setBusy} onCommitted={showResult} />}
      <Paper elevation={0} sx={importPanel}>
        <Stack spacing={2}>
          <Typography variant='h6' sx={{ fontWeight: 700 }}>Import History</Typography>
          {stores.filter(store => store.seed_products > 0).map(store => (
            <Alert severity='info' key={store.store}>
              System seed · M5 {store.store} · {store.seed_products} products · {store.orders.toLocaleString()} orders
            </Alert>
          ))}
          {historyError && <Alert severity='error' action={<Button size='small' color='inherit'
            onClick={() => setRefresh((value) => value + 1)}>Retry</Button>}>{historyError}</Alert>}
          {detailError && <Alert severity='error'>{detailError}</Alert>}
          {!history && !historyError && <Typography variant='body2' role='status'>Loading history…</Typography>}
          {history?.items.length === 0 && <Typography variant='body2'>No administrator uploads on this page.</Typography>}
          {history && history.items.length > 0 && (
            <TableContainer sx={{ maxWidth: '100%' }} tabIndex={0} aria-label='Scrollable import history'>
              <Table size='small' aria-label='Import history'>
                <TableHead><TableRow>
                  <SortableHeader {...sortHeaders} column='uploaded'>Uploaded</SortableHeader><SortableHeader {...sortHeaders} column='file'>File</SortableHeader><SortableHeader {...sortHeaders} column='source'>Source</SortableHeader>
                  <SortableHeader {...sortHeaders} column='status'>Status</SortableHeader><SortableHeader {...sortHeaders} column='rows'>Rows</SortableHeader><TableCell>Details</TableCell>
                </TableRow></TableHead>
                <TableBody>
                  {history.items.map((entry) => (
                    <TableRow key={entry.id} selected={entry.id === batch?.id}>
                      <TableCell>{new Date(entry.created_at).toLocaleString()}</TableCell>
                      <TableCell sx={{ overflowWrap: 'anywhere' }}>{entry.file_name ?? 'CSV upload'}</TableCell>
                      <TableCell>{entry.source_system}</TableCell>
                      <TableCell><Chip size='small' label={importStatus(entry)} /></TableCell>
                      <TableCell>{entry.report.row_count}</TableCell>
                      <TableCell><Button size='small' onClick={() => openBatch(entry.id)}
                        disabled={busy || opening || entry.id === batch?.id}>
                        {entry.id === batch?.id ? 'Open' : 'View'}
                      </Button></TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
          {(offset > 0 || history?.next_offset != null) && <Stack direction='row' spacing={1} alignItems='center'>
            <Button size='small' disabled={offset === 0 || busy || opening} onClick={() => changeHistoryPage(offset - historyPageSize)}>Previous</Button>
            <Typography variant='body2'>Page {Math.floor(offset / historyPageSize) + 1}</Typography>
            <Button size='small' disabled={history?.next_offset == null || busy || opening}
              onClick={() => { if (history?.next_offset != null) changeHistoryPage(history.next_offset) }}>Next</Button>
          </Stack>}
        </Stack>
      </Paper>
    </Stack>
  )
}
