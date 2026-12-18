import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert, Box, Button, Chip, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, Typography,
} from '@mui/material'
import { Link } from 'react-router-dom'
import { importError, importsApi } from '../../api/imports'
import type { CoverageConfirmation, ImportBatch, ImportCommitRequest, ImportIssue, ImportLine, ImportPage, ImportRow, ImportRowSort } from '../../types/imports'
import { ImportCoverage } from './ImportCoverage'
import type { CoverageDraft } from './ImportCoverage'
import { importPanel } from './importPanel'
import { importStatus } from './importStatus'

import SortableHeader from '../SortableHeader'
import { nextSort, type TableSort } from '../../utils/table-sort'

const rowColumns = {
  row: 'Row', invoice: 'Invoice', sku: 'SKU', quantity: 'Quantity', price: 'Unit price',
  date: 'Order time (UTC)', channel: 'Channel', issues: 'Issues',
} satisfies Partial<Record<ImportRowSort, string>>

const pageSize = 25
const repreviewCodes = ['stale_preview', 'stale_products', 'invoice_conflict', 'batch_not_found', 'm5_conflict']

function completedUtcDay() {
  return new Date(Date.now() - 86400000).toISOString().slice(0, 10)
}

export function ImportReview({ batch, disabled, retry, onRetry, onBusy, onCommitted }: {
  batch: ImportBatch
  disabled: boolean
  retry: ImportCommitRequest | null
  onRetry: (request: ImportCommitRequest | null) => void
  onBusy: (busy: boolean) => void
  onCommitted: (batch: ImportBatch) => void
}) {
  const [offset, setOffset] = useState(0)
  const [sort, setSort] = useState<TableSort<ImportRowSort> | undefined>(
    batch.report.error_count ? { sort_by: 'issues', sort_direction: 'desc' } : undefined)
  const [rows, setRows] = useState<ImportPage<ImportRow> | null>(null)
  const [rowError, setRowError] = useState('')
  const [rowRefresh, setRowRefresh] = useState(0)
  const [drafts, setDrafts] = useState<CoverageDraft[]>([])
  const [error, setError] = useState('')
  const [needsPreview, setNeedsPreview] = useState(false)
  const submitting = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    importsApi.rows(batch.id, offset, pageSize, controller.signal, sort).then((page) => {
      if (controller.signal.aborted) return
      setRows(page)
      setRowError('')
    }).catch((err) => {
      if (!controller.signal.aborted) setRowError(importError(err).message)
    })
    return () => controller.abort()
  }, [batch.id, batch.status, offset, rowRefresh, sort])

  function changePage(next: number) {
    setRows(null)
    setRowError('')
    setOffset(next)
  }

  const sortHeaders = {
    sort,
    onSort: (column: ImportRowSort) => {
      setSort((current) => nextSort(current, column))
      changePage(0)
    },
  }

  function addCoverage(line: ImportLine) {
    if (drafts.length >= 200 || drafts.some((draft) => draft.product_id === line.product_id)) return
    setDrafts([...drafts, {
      product_id: line.product_id, sku: line.sku, observed_from: '', observed_through: '',
      product_tracked_from: '', confirms_complete_sales: false, confirms_product_tracked: false,
      assumptions: '',
    }])
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (disabled || submitting.current || needsPreview || batch.status !== 'ready') return
    if (!retry && !rows) return
    let request = retry
    if (!request) {
      const coverage: CoverageConfirmation[] = []
      for (const draft of drafts) {
        if (!draft.product_tracked_from || !draft.observed_from || !draft.observed_through
          || draft.product_tracked_from > draft.observed_from || draft.observed_from > draft.observed_through
          || draft.observed_through > completedUtcDay()
          || !draft.confirms_complete_sales || !draft.confirms_product_tracked || !draft.assumptions.trim()) {
          setError(`Complete the dates, assumptions, and both confirmations for ${draft.sku}. Use completed UTC days.`)
          return
        }
        coverage.push({
          product_id: draft.product_id, observed_from: draft.observed_from,
          observed_through: draft.observed_through, product_tracked_from: draft.product_tracked_from,
          confirms_complete_sales: true, confirms_product_tracked: true, assumptions: draft.assumptions.trim(),
        })
      }
      request = { request_key: crypto.randomUUID(), coverage }
    }
    submitting.current = true
    onBusy(true)
    setError('')
    try {
      const committed = await importsApi.commit(batch.id, request)
      onRetry(null)
      onCommitted(committed)
    } catch (err) {
      const failure = importError(err)
      if (failure.status === undefined || failure.status >= 500 || failure.status === 408) {
        onRetry(request)
        setError('The commit result is uncertain. Retry this commit to send the same request key and coverage.')
      } else {
        onRetry(null)
        setNeedsPreview(repreviewCodes.includes(failure.code ?? ''))
        if (failure.code === 'already_committed') {
          try {
            onCommitted(await importsApi.detail(batch.id))
            return
          } catch {
            setError('This batch was already committed. Open it from import history to see the result.')
            return
          }
        }
        setError(failure.message)
      }
    } finally {
      submitting.current = false
      onBusy(false)
    }
  }

  const report = batch.report
  const breakdown = report.invoice_breakdown
  const summary = batch.commit_summary
  const m5 = report.m5
  const editable = !m5 && batch.status === 'ready' && !needsPreview && !retry

  return (
    <Paper elevation={0} sx={importPanel}>
      <Stack spacing={2}>
        <Stack direction='row' alignItems='center' spacing={1}>
          <Typography variant='h6' sx={{ fontWeight: 700 }}>
            {batch.status === 'committed' ? 'Import result' : 'Review preview'}
          </Typography>
          <Chip size='small' label={importStatus(batch)} color={batch.status === 'blocked' ? 'error' : 'success'} />
        </Stack>
        <Typography variant='body2' color='text.secondary' sx={{ overflowWrap: 'anywhere' }}>
          {batch.file_name ?? 'CSV upload'} · {batch.source_system} · Batch {batch.id}
        </Typography>
        <Stack direction='row' spacing={1} flexWrap='wrap' useFlexGap>
          <Chip size='small' label={`${report.row_count} rows`} />
          {breakdown && <>
            <Chip size='small' label={`${breakdown.new} new ${m5 ? 'or updated days' : 'invoices'}`} />
            <Chip size='small' label={`${breakdown.duplicate} duplicates`} />
            <Chip size='small' label={`${breakdown.conflicting} conflicts`} />
          </>}
          <Chip size='small' label={`${report.error_count} errors`} />
          <Chip size='small' label={`${report.warning_count} warnings`} />
        </Stack>
        {m5 && <Alert severity={report.error_count ? 'error' : 'info'}>
          {m5.store} · {m5.items} matched products · {m5.first} to {m5.last} · {m5.new_days} new item-days.
          {batch.status === 'ready' && !m5.new_days && ' All selected sales and zero-sale days are already recorded. There is nothing to commit.'}
          {!!report.error_count && ' Review mismatched quantities or prices before uploading again.'}
        </Alert>}
        {m5 && batch.status === 'ready' && <Stack direction='row' spacing={1}>
          {m5.new_days === 0 ? <>
            <Button variant='contained' disabled>Nothing to import</Button>
            <Button component={Link} to='/sales?tab=trends'>View sales trends</Button>
          </> : <Button component='a' href='#import-confirmation' variant='outlined'>Review coverage and commit</Button>}
        </Stack>}
        {summary && <Alert severity='success'>
          Imported {summary.imported_invoices} invoices and {summary.imported_items} items.
          {' '}Skipped {summary.duplicate_invoices} duplicate invoices. Total {summary.imported_total}.
        </Alert>}
        {batch.coverage_changes.map((change) => (
          <Box key={change.product_id}>
            <Typography variant='subtitle2'>Coverage for product #{change.product_id}</Typography>
            <Typography variant='body2' color='text.secondary' sx={{ overflowWrap: 'anywhere' }}>
              {change.previous ? `${change.previous.observed_from} to ${change.previous.observed_through} (${change.previous.dataset_version})` : 'First declaration'}
              {' → '}{change.current.observed_from} to {change.current.observed_through} ({change.current.dataset_version})
            </Typography>
          </Box>
        ))}
        <details>
          <summary>Batch provenance</summary>
          <Typography variant='body2' sx={{ overflowWrap: 'anywhere' }}>
            Uploaded by #{batch.uploaded_by_user_id} on {new Date(batch.created_at).toLocaleString()}.
            {batch.committed_at && ` Committed by #${batch.committed_by_user_id} on ${new Date(batch.committed_at).toLocaleString()}.`}
            {' '}Parser version {batch.parser_version}. SHA-256 {batch.file_sha256}.
          </Typography>
          {Object.entries(batch.mapping).map(([field, header]) => (
            <Typography key={field} variant='body2' sx={{ overflowWrap: 'anywhere' }}>{field} ← {header}</Typography>
          ))}
        </details>
        {report.issues.map((issue, index) => (
          <Alert key={index} severity={issue.warning ? 'warning' : 'error'}>{issueText(issue)}</Alert>
        ))}
        {batch.status === 'blocked' && <Alert severity='warning'>
          Correct the CSV or its column mapping and create a fresh preview.
        </Alert>}
        {rowError && <Alert severity='error' action={<Button size='small' color='inherit'
          onClick={() => setRowRefresh((value) => value + 1)}>Retry</Button>}>{rowError}</Alert>}
        {!rows && !rowError && <Typography variant='body2' role='status'>Loading rows…</Typography>}
        {rows && rows.items.length === 0 && <Typography variant='body2'>No data rows in this preview.</Typography>}
        {rows && rows.items.length > 0 && <>
          <TableContainer sx={{ maxWidth: '100%' }} tabIndex={0} aria-label='Scrollable preview rows'>
            <Table size='small' aria-label='Preview rows'>
              <TableHead><TableRow>
                {(Object.keys(rowColumns) as (keyof typeof rowColumns)[]).map((column) => (
                  <SortableHeader key={column} {...sortHeaders} column={column}>{rowColumns[column]}</SortableHeader>
                ))}
                {batch.status === 'committed' && <SortableHeader {...sortHeaders} column='order'>Sales Order ID</SortableHeader>}
                {editable && <TableCell>Coverage</TableCell>}
              </TableRow></TableHead>
              <TableBody>
                {rows.items.map(({ row_number, normalized: line, issues, sales_order_id }) => (
                  <TableRow key={row_number}>
                    <TableCell>{row_number}</TableCell>
                    <TableCell>{line?.invoice_no ?? '—'}</TableCell>
                    <TableCell>{line?.sku ?? '—'}
                      {line?.classification && <Typography variant='caption' display='block'>
                        {line.classification} · Week {line.wm_yr_wk ?? '—'}
                      </Typography>}
                    </TableCell>
                    <TableCell>{line?.quantity ?? '—'}</TableCell>
                    <TableCell>{line?.unit_price ?? '—'}</TableCell>
                    <TableCell>{line?.order_date ?? '—'}</TableCell>
                    <TableCell>{line?.sales_channel ?? '—'}</TableCell>
                    <TableCell sx={{ minWidth: issues.length ? 180 : 0 }}>
                      {issues.map((issue, index) => <Typography key={index} variant='body2'>
                        {issue.warning ? 'Warning' : 'Error'} · {issueText(issue)}
                      </Typography>)}
                      {issues.length === 0 && '—'}
                    </TableCell>
                    {batch.status === 'committed' && <TableCell sx={{ whiteSpace: 'nowrap' }}>
                      {sales_order_id == null ? '—' : (
                        <Button component={Link} to={`/sales?orderId=${sales_order_id}`} size='small'>
                          #{sales_order_id}
                        </Button>
                      )}
                    </TableCell>}
                    {editable && <TableCell>{line && <Button size='small'
                      aria-label={`Add coverage for ${line.sku}`}
                      disabled={disabled || drafts.length >= 200 || drafts.some((draft) => draft.product_id === line.product_id)}
                      onClick={() => addCoverage(line)}>Add</Button>}</TableCell>}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
          <Stack direction='row' spacing={1} alignItems='center'>
            <Button size='small' disabled={disabled || offset === 0} onClick={() => changePage(offset - pageSize)}>Previous</Button>
            <Typography variant='body2'>Page {Math.floor(offset / pageSize) + 1}</Typography>
            <Button size='small' disabled={disabled || rows.next_offset === null}
              onClick={() => { if (rows.next_offset !== null) changePage(rows.next_offset) }}>Next</Button>
          </Stack>
        </>}
        {batch.status === 'ready' && (!m5 || m5.new_days > 0) && <Stack id='import-confirmation' component='form' spacing={2} onSubmit={submit}>
          {m5 ? <Alert severity='info'>
            Committing confirms full daily coverage from the first recorded sale through the last uploaded day,
            including zero sales. All-zero series use the entire calendar window. Current stock stays unchanged.
          </Alert> : <>
          <Typography variant='subtitle1' sx={{ fontWeight: 600 }}>Optional forecast coverage</Typography>
          <Typography variant='body2' color='text.secondary'>
            Add coverage from a product row only for complete UTC days. Commit records historical sales without changing stock.
          </Typography>
          {drafts.map((draft) => <ImportCoverage key={draft.product_id} draft={draft}
            disabled={!editable || disabled}
            latestDate={completedUtcDay()}
            onChange={(value) => setDrafts((items) => items.map((item) => item.product_id === value.product_id ? value : item))}
            onRemove={() => setDrafts((items) => items.filter((item) => item.product_id !== draft.product_id))} />)}
          </>}
          {(error || retry) && <Alert severity='error'>
            {error || 'The commit result is uncertain. Retry with the original request.'}
          </Alert>}
          <Box>
            {needsPreview
              ? <Button component='a' href='#import-upload' variant='outlined'>Return to upload for a fresh preview</Button>
              : <Button type='submit' variant='contained' disabled={disabled || (!rows && !retry)}>
                {retry ? 'Retry commit' : 'Commit historical sales'}
              </Button>}
          </Box>
        </Stack>}
        {summary && <Stack direction='row' spacing={1}>
          <Button component={Link} to={m5 ? '/sales?tab=trends' : '/sales'}>View sales</Button>
          {batch.coverage_changes.length > 0 && <Button component={Link} to='/products'>View products</Button>}
        </Stack>}
      </Stack>
    </Paper>
  )
}

function issueText(issue: ImportIssue) {
  return `${issue.field ? `${issue.field} · ` : ''}${issue.message}`
}
