import { useEffect, useRef, useState } from 'react'
import { createPortal, flushSync } from 'react-dom'
import {
  Alert, Autocomplete, Button, CircularProgress, Dialog, DialogActions, DialogContent,
  DialogTitle, FormControl, FormControlLabel, FormLabel, Radio, RadioGroup, Stack,
  TextField, Typography,
} from '@mui/material'
import { decisionApi } from '../../api/decision'
import { apiErrorMessage } from '../../api/errors'
import type { BatchReportBatch, BatchReportOption, BatchReportRecommendation, ReviewStatus } from '../../types/replenishment'
import { formatDay, formatQuantity, formatTimestamp, modelLabel, weekLabel } from '../../utils/format'
import { recommendationPriorityLabels } from '../../utils/recommendation-priority'
import '../../utils/batch-print.css'

const statusLabels: Record<ReviewStatus, string> = {
  pending: 'Awaiting decision',
  approved: 'Approved',
  modified: 'Modified',
  rejected: 'Rejected',
}

function batchLabel(batch: BatchReportOption) {
  const date = batch.review_date ? formatDay(batch.review_date) : 'Undated review'
  return `${date} · Forecast run ${batch.run_id.slice(0, 8)}`
}

function RecommendationReport({ item }: { item: BatchReportRecommendation }) {
  const { decision, snapshot } = item
  const { diagnostics, result, forecast } = snapshot
  const shortage = diagnostics?.status === 'available' ? diagnostics : null
  const hasWeeklyForecast = Array.isArray(forecast) && forecast.length > 0
  const planningFigures = [
    { label: 'Inventory position', value: result?.inventory_position },
    { label: 'Target stock', value: result?.target_stock },
    { label: 'Forecast demand', value: result?.protection_demand,
      period: result?.protection_weeks ? ` over ${weekLabel(result.protection_weeks)}` : '' },
  ].flatMap(({ label, value, period = '' }) =>
    value == null ? [] : [`${label} ${formatQuantity(value)} units${period}`])
  return (
    <article>
      <h3>{item.product_name} {item.product_sku && <small>{item.product_sku}</small>}</h3>
      <p><strong>{statusLabels[item.status]}</strong> · Suggested order {formatQuantity(item.suggested_quantity)} units
        {decision && <> · Final quantity {formatQuantity(decision.quantity)} units</>}
      </p>
      {decision && <p>Reviewed {formatTimestamp(decision.created_at)} · User #{decision.user_id}</p>}
      {decision?.reason && <p className='batch-print-comment'><strong>Reviewer comment</strong> <br />{decision.reason}</p>}
      <p><strong>{recommendationPriorityLabels[item.priority].label}</strong>
        {shortage?.first_shortage_period_start && <> · First projected shortage {formatDay(shortage.first_shortage_period_start)}
          {shortage.first_shortage_quantity != null && <> ({formatQuantity(shortage.first_shortage_quantity)} units)</>}
        </>}
      </p>
      {item.review_block_reason && <p>{item.review_block_reason}</p>}
      {planningFigures.length > 0 && <p>{planningFigures.join(' · ')}</p>}
      {hasWeeklyForecast ? <>
        <p><strong>Weekly forecast</strong>{snapshot.model && <> · {modelLabel(snapshot.model)}</>}</p>
        <dl className='batch-print-forecast'>
          {forecast.map((week) => <div key={week.period_start}>
            <dt>{formatDay(week.period_start)}</dt><dd>{formatQuantity(week.quantity)} units</dd>
          </div>)}
        </dl>
      </> : <p>Weekly forecast figures unavailable.</p>}
    </article>
  )
}

function PrintDocument({ batches, range }: { batches: BatchReportBatch[]; range: string | null }) {
  return createPortal(
    <main className='batch-print-document'>
      <h1>Replenishment recommendations and decisions</h1>
      {range && <p>Review dates {range}</p>}
      <p>Prepared {formatTimestamp(new Date().toISOString())}</p>
      {batches.map(({ id, review_date, run_id, items, counts }) =>
        <section key={id}>
          <header>
            <h2>{review_date ? formatDay(review_date) : 'Undated review'}</h2>
            <p>Forecast run {run_id}</p>
            <p>{items.length} {items.length === 1 ? 'recommendation' : 'recommendations'}
              {' · '}{counts.pending} awaiting decision · {counts.approved} approved
              {' · '}{counts.modified} modified · {counts.rejected} rejected
            </p>
          </header>
          {items.map((item) => <RecommendationReport key={item.id} item={item} />)}
        </section>,
      )}
    </main>,
    document.body,
  )
}

export default function BatchPrintDialog({ runId, onClose }: { runId?: string; onClose: () => void }) {
  const [attempt, setAttempt] = useState(0)
  const [options, setOptions] = useState<BatchReportOption[]>()
  const [catalogError, setCatalogError] = useState('')
  const [printError, setPrintError] = useState('')
  const [mode, setMode] = useState('batch')
  const [batch, setBatch] = useState<BatchReportOption | null>(null)
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')
  const [printing, setPrinting] = useState(false)
  const [report, setReport] = useState<{ batches: BatchReportBatch[]; range: string | null }>()
  const [rangeResult, setRangeResult] = useState<{ key: string; count: number; error?: string }>()
  const [rangeAttempt, setRangeAttempt] = useState(0)
  const request = useRef<AbortController>(null)

  const invalidRange = Boolean(fromDate && toDate && fromDate > toDate)
  const rangeKey = mode === 'range' && fromDate && toDate && !invalidRange ? `${fromDate}/${toDate}` : ''
  const rangeLookup = rangeResult?.key === rangeKey ? rangeResult : undefined
  const canPrint = mode === 'batch' ? Boolean(batch) : (rangeLookup?.count ?? 0) > 0

  useEffect(() => {
    const controller = new AbortController()
    request.current = controller
    decisionApi.batchReportOptions(controller.signal).then((options) => {
      if (controller.signal.aborted) return
      const selected = options.find((option) => option.run_id === runId) ?? options[0] ?? null
      const date = selected?.review_date ?? options.find((option) => option.review_date)?.review_date ?? ''
      setOptions(options)
      setBatch(selected)
      setFromDate(date)
      setToDate(date)
    }).catch((error) => {
      if (!controller.signal.aborted) setCatalogError(apiErrorMessage(error, 'Could not load forecast batches.'))
    })
    return () => controller.abort()
  }, [attempt, runId])

  useEffect(() => {
    if (!rangeKey) return
    const controller = new AbortController()
    decisionApi.batchReportOptions(controller.signal, { from_date: fromDate, to_date: toDate }).then((options) => {
      if (!controller.signal.aborted) setRangeResult({ key: rangeKey, count: options.length })
    }).catch((error) => {
      if (!controller.signal.aborted) setRangeResult({
        key: rangeKey, count: 0, error: apiErrorMessage(error, 'Could not load batches for this date range.'),
      })
    })
    return () => controller.abort()
  }, [rangeKey, fromDate, toDate, rangeAttempt])

  useEffect(() => {
    const clearReport = () => setReport(undefined)
    window.addEventListener('afterprint', clearReport)
    return () => window.removeEventListener('afterprint', clearReport)
  }, [])

  async function print() {
    const controller = request.current
    const selection = mode === 'batch' ? batch && { run_id: batch.run_id } : { from_date: fromDate, to_date: toDate }
    if (!controller || printing || !canPrint || !selection) return
    setPrintError('')
    setPrinting(true)
    try {
      const batches = await decisionApi.batchReport(selection, controller.signal)
      if (controller.signal.aborted) return
      if (!batches.length) {
        setPrintError('No recommendations were found for this selection.')
        return
      }
      const range = mode === 'range' ? `${formatDay(fromDate)} to ${formatDay(toDate)}` : null
      flushSync(() => setReport({ batches, range }))
      window.print()
    } catch (error) {
      if (!controller.signal.aborted) {
        setReport(undefined)
        setPrintError(apiErrorMessage(error, 'Could not prepare the print report.'))
      }
    } finally {
      if (!controller.signal.aborted) setPrinting(false)
    }
  }

  return (
    <>
      <Dialog open onClose={onClose} fullWidth maxWidth='sm' aria-labelledby='batch-print-title'>
        <DialogTitle id='batch-print-title'>Print replenishment report</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            {catalogError ? <Alert severity='error' action={<Button color='inherit' onClick={() => {
              setCatalogError('')
              setAttempt((attempt) => attempt + 1)
            }}>Retry</Button>}>{catalogError}</Alert>
              : !options ? <CircularProgress size={24} aria-label='Loading forecast batches' />
              : options.length === 0 ? <Alert severity='info'>There are no saved batch recommendations to print.</Alert>
              : <>
                <FormControl disabled={printing}>
                  <FormLabel id='batch-print-scope'>Report scope</FormLabel>
                  <RadioGroup row aria-labelledby='batch-print-scope' value={mode} onChange={(_, value) => {
                    setPrintError('')
                    setMode(value)
                  }}>
                    <FormControlLabel value='batch' control={<Radio />} label='One batch' />
                    <FormControlLabel value='range' control={<Radio />} label='Review date range' />
                  </RadioGroup>
                </FormControl>
                {mode === 'batch' ? <Autocomplete
                  options={options}
                  value={batch}
                  disabled={printing}
                  getOptionKey={(option) => option.id}
                  getOptionLabel={batchLabel}
                  isOptionEqualToValue={(option, value) => option.id === value.id}
                  onChange={(_, value) => { setPrintError(''); setBatch(value) }}
                  renderInput={(params) => <TextField {...params} label='Forecast batch' />}
                /> : <>
                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                    <TextField fullWidth type='date' label='From review date' value={fromDate} disabled={printing}
                      slotProps={{ inputLabel: { shrink: true } }}
                      onChange={(event) => { setPrintError(''); setFromDate(event.target.value) }} />
                    <TextField fullWidth type='date' label='Through review date' value={toDate} disabled={printing}
                      slotProps={{ inputLabel: { shrink: true } }} error={invalidRange}
                      helperText={invalidRange ? 'Choose an end date on or after the start date.' : undefined}
                      onChange={(event) => { setPrintError(''); setToDate(event.target.value) }} />
                  </Stack>
                  {rangeKey && (rangeLookup?.error
                    ? <Alert severity='error' action={<Button color='inherit' onClick={() => {
                      setRangeResult(undefined)
                      setRangeAttempt((attempt) => attempt + 1)
                    }}>Retry</Button>}>{rangeLookup.error}</Alert>
                    : <Typography variant='body2' color='text.secondary' role='status'>
                      {rangeLookup
                        ? `${rangeLookup.count} ${rangeLookup.count === 1 ? 'batch' : 'batches'} in this date range`
                        : 'Checking review dates…'}
                    </Typography>)}
                </>}
              </>}
            {printError && <Alert severity='error'>{printError}</Alert>}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Close</Button>
          <Button variant='contained' loading={printing} disabled={!canPrint} onClick={() => void print()}>Print</Button>
        </DialogActions>
      </Dialog>
      {report && <PrintDocument {...report} />}
    </>
  )
}
