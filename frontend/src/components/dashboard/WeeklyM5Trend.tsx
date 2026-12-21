import { useEffect, useRef, useState } from 'react'
import { Alert, Box, Button, Checkbox, CircularProgress, FormControlLabel, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material'
import { dashboardApi } from '../../api/dashboard'
import { apiErrorMessage } from '../../api/errors'
import type { WeeklyM5Trend, WeeklySalesRange } from '../../types/dashboard'
import { addDays, dateAtUtc, formatDay, formatQuantity } from '../../utils/format'

const shortDate = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' })
const fullDate = new Intl.DateTimeFormat(undefined, { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' })
const monthAndYear = new Intl.DateTimeFormat(undefined, { month: 'short', year: 'numeric', timeZone: 'UTC' })
const dayMs = 24 * 60 * 60 * 1000
const weekMs = 7 * dayMs
const chartHeight = 204
const chartLeft = 48
const chartTop = 26
const chartBottom = 172

function SalesChart({ weeks, daily }: { weeks: WeeklyM5Trend['weeks']; daily: boolean }) {
  const chartContainerRef = useRef<HTMLDivElement>(null)
  const [chartWidth, setChartWidth] = useState(320)

  useEffect(() => {
    const container = chartContainerRef.current
    if (!container) return

    const observer = new ResizeObserver(([entry]) => {
      setChartWidth(Math.max(160, Math.floor(entry.contentRect.width)))
    })
    observer.observe(container)
    return () => observer.disconnect()
  }, [])

  const chartRight = chartWidth - 48
  const plotWidth = chartRight - chartLeft
  const start = dateAtUtc(weeks[0].week).getTime()
  const end = dateAtUtc(weeks[weeks.length - 1].week).getTime()
  const startYear = new Date(start).getUTCFullYear()
  const sameYear = startYear === new Date(end).getUTCFullYear()
  const periodMs = daily ? dayMs : weekMs
  const span = (end - start) / periodMs
  const multiYear = end - start > 104 * weekMs
  const labelSpacing = sameYear ? 72 : 100
  const tickStep = Math.max(1, Math.ceil(span / Math.min(7, Math.max(1, plotWidth / labelSpacing))))
  const dateTicks = [start]
  for (let offset = tickStep; offset < span; offset += tickStep) {
    if ((span - offset) / span * plotWidth >= labelSpacing) dateTicks.push(start + offset * periodMs)
  }
  if (end > start && plotWidth >= labelSpacing) dateTicks.push(end)
  const maxUnits = weeks.reduce((max, point) => Math.max(max, point.actual ?? 0, point.forecast ?? 0, point.forecast_upper ?? 0), 1)
  const step = 10 ** Math.floor(Math.log10(maxUnits / 4))
  const interval = Math.max(1, Math.ceil(maxUnits / (4 * step)) * step)
  const ticks = [0, 1, 2, 3, 4]
  const x = (date: number) => chartLeft + plotWidth * (end === start
    ? 0.5 : (date - start) / (end - start))
  const y = (units: number) => chartBottom - (chartBottom - chartTop) * units / (4 * interval)
  const series = [
    { key: 'actual', label: 'Total units sold', color: '#177459', dash: undefined },
    { key: 'forecast', label: 'Forecast', color: '#3156a9', dash: '6 5' },
  ] as const
  const visible = series.filter(({ key }) => weeks.some((week) => week[key] !== null))
  const hasForecast = visible.some(({ key }) => key === 'forecast')
  const bounds = weeks.flatMap(({ week, forecast_lower, forecast_upper }) =>
    forecast_lower === null || forecast_upper === null ? []
      : [{ week, x: x(dateAtUtc(week).getTime()), lower: y(forecast_lower), upper: y(forecast_upper) }])
  const hasBounds = bounds.length > 0
  const band = [
    ...bounds.map((point) => `${point.x},${point.upper}`),
    ...[...bounds].reverse().map((point) => `${point.x},${point.lower}`),
  ].join(' ')

  return (
    <Box sx={{ minWidth: 0 }}>
      <Stack direction='row' gap={1.5} useFlexGap flexWrap='wrap' alignItems='center' sx={{ mb: 0.5 }}>
        {visible.map((line) => (
          <Stack key={line.key} direction='row' spacing={0.75} alignItems='center'>
            <Box aria-hidden sx={{ width: 16, borderTop: `2px ${line.dash ? 'dashed' : 'solid'} ${line.color}` }} />
            <Typography variant='caption' color='text.secondary'>{line.label}</Typography>
          </Stack>
        ))}
        {hasBounds && <Stack direction='row' spacing={0.75} alignItems='center'>
          <Box aria-hidden sx={{ width: 16, height: 8, bgcolor: 'rgba(49, 86, 169, 0.15)', borderRadius: 0.5 }} />
          <Typography variant='caption' color='text.secondary'>Estimated 90% prediction interval</Typography>
        </Stack>}
        {sameYear && <Typography variant='caption' color='text.secondary' sx={{ ml: 'auto' }}>{startYear}</Typography>}
      </Stack>
      <Box ref={chartContainerRef}>
        <Box component='svg' role='img' aria-label={daily ? 'Daily sales totals from M5 and recorded orders'
          : 'Weekly sales totals from M5 and recorded orders, with forecast when selected'}
          viewBox={`0 0 ${chartWidth} ${chartHeight}`} sx={{ display: 'block', width: '100%', fontSize: 11 }}>
          <text x={chartLeft} y={12} fill='#4b5563'>Units</text>
          {ticks.map((tick) => (
            <g key={tick}>
              <line x1={chartLeft} x2={chartRight} y1={y(tick * interval)} y2={y(tick * interval)}
                stroke={tick === 0 ? '#cbd5d1' : '#e8edeb'} />
              <text x={chartLeft - 10} y={y(tick * interval) + 4} textAnchor='end' fill='#4b5563'>{formatQuantity(tick * interval)}</text>
            </g>
          ))}
          {dateTicks.map((date) => {
            const position = x(date)
            const label = (sameYear ? shortDate : multiYear ? monthAndYear : fullDate).format(date)
            return <g key={date} textAnchor='middle'>
              <line x1={position} x2={position} y1={chartBottom} y2={chartBottom + 4} stroke='#9ca3af' />
              <text x={position} y={chartBottom + 19} fill='#4b5563'>{label}</text>
            </g>
          })}
          {bounds.length > 1 && <polygon points={band} fill='#3156a9' fillOpacity={0.15} stroke='#3156a9' strokeOpacity={0.35} />}
          {bounds.length === 1 && <g stroke='#3156a9' strokeOpacity={0.55}>
            <line x1={bounds[0].x} x2={bounds[0].x} y1={bounds[0].upper} y2={bounds[0].lower} />
            {[bounds[0].upper, bounds[0].lower].map((value, index) => (
              <line key={index} x1={bounds[0].x - 5} x2={bounds[0].x + 5} y1={value} y2={value} />
            ))}
          </g>}
          {visible.map(({ key, color, dash, label }) => {
            const points = weeks.flatMap((row) => row[key] === null ? [] : [{
              ...row, date: dateAtUtc(row.week).getTime(), units: row[key],
            }])
            const path = points.map((point, index) => {
              const connected = index > 0 && point.date - points[index - 1].date === periodMs
              return `${connected ? 'L' : 'M'} ${x(point.date)},${y(point.units)}`
            }).join(' ')
            return <g key={key}>
              <path d={path} fill='none'
                stroke={color} strokeWidth={2} strokeDasharray={dash} strokeLinejoin='round' />
              {points.map((point) => (
                <circle key={point.week} cx={x(point.date)} cy={y(point.units)} r={2.5} fill={color} stroke='transparent' strokeWidth={8}>
                <title>{`${daily ? formatDay(point.week) : fullDate.formatRange(new Date(point.date), new Date(point.date + 6 * dayMs))} · ${label}: ${formatQuantity(point.units)}`}
                  {key === 'actual' && ` · M5: ${formatQuantity(point.m5_units ?? 0)} · Other orders: ${formatQuantity(point.recorded_units ?? 0)}`}
                </title>
                </circle>
              ))}
            </g>
          })}
        </Box>
      </Box>
      <Box component='details' sx={{ mt: 1, fontSize: '0.875rem' }}>
        <summary>{daily ? 'Daily values' : 'Weekly values'}</summary>
        <Box sx={{ overflowX: 'auto' }}>
          <Box component='table' sx={{ mt: 1, width: '100%', textAlign: 'left',
            '& th, & td': { px: 1, py: 0.75, whiteSpace: 'nowrap', borderBottom: '1px solid', borderColor: 'divider' } }}>
            <thead><tr>
              <th scope='col'>{daily ? 'Date' : 'Week'}</th><th scope='col'>M5 units</th><th scope='col'>Other order units</th><th scope='col'>Total units sold</th>
              {hasForecast && <th scope='col'>Forecast units</th>}
              {hasBounds && <><th scope='col'>Lower bound</th><th scope='col'>Upper bound</th></>}
            </tr></thead>
            <tbody>{weeks.map(({ week, actual, m5_units, recorded_units, forecast, forecast_lower, forecast_upper }) => (
              <tr key={week}>
                <th scope='row'>{daily ? formatDay(week) : fullDate.formatRange(dateAtUtc(week), dateAtUtc(addDays(week, 6)))}</th>
                <td>{m5_units === null ? '—' : formatQuantity(m5_units)}</td>
                <td>{recorded_units === null ? '—' : formatQuantity(recorded_units)}</td>
                <td>{actual === null ? '—' : formatQuantity(actual)}</td>
                {hasForecast && <td>{forecast === null ? '—' : formatQuantity(forecast)}</td>}
                {hasBounds && <>
                  <td>{forecast_lower === null ? '—' : formatQuantity(forecast_lower)}</td>
                  <td>{forecast_upper === null ? '—' : formatQuantity(forecast_upper)}</td>
                </>}
              </tr>
            ))}</tbody>
          </Box>
        </Box>
      </Box>
    </Box>
  )
}

export default function WeeklyM5Chart({ refresh }: { refresh: number }) {
  const [groupBy, setGroupBy] = useState<'daily' | 'weekly'>('daily')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [range, setRange] = useState<WeeklySalesRange>()
  const [productId, setProductId] = useState<number>()
  const [runId, setRunId] = useState('')
  const [onlyRecommended, setOnlyRecommended] = useState(false)
  const [data, setData] = useState<WeeklyM5Trend>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const daily = groupBy === 'daily'

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    dashboardApi.weeklySales(productId, runId || undefined, range, groupBy, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return
        if (onlyRecommended && runId && !result.runs.some((run) => run.id === runId && run.has_recommendations)) {
          setRunId('')
          return
        }
        setData(result)
      })
      .catch((cause) => { if (!controller.signal.aborted) setError(apiErrorMessage(cause, 'Could not load sales.')) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [productId, runId, refresh, onlyRecommended, range, groupBy])

  const runs = data?.runs.filter((run) => !onlyRecommended || run.has_recommendations) ?? []

  function resetRange() {
    setDateFrom('')
    setDateTo('')
    setRange(undefined)
  }

  return (
    <Paper component='section' elevation={0} sx={{ p: { xs: 2, md: 3 }, borderRadius: 3, mb: 3 }}>
      <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent='space-between' spacing={2} sx={{ mb: 2 }}>
        <Box>
          <Typography variant='h6' component='h2'>Units sold</Typography>
          <Typography variant='body2' color='text.secondary'>
            {range ? `${formatDay(range.date_from)} to ${formatDay(range.date_to)}`
              : 'Latest sales · 12-week view'}
          </Typography>
        </Box>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
          <TextField select label='Group by' size='small' value={groupBy} sx={{ minWidth: 116 }}
            onChange={(event) => {
              setGroupBy(event.target.value as 'daily' | 'weekly')
              setRunId('')
            }}>
            <MenuItem value='daily'>Day</MenuItem>
            <MenuItem value='weekly'>Week</MenuItem>
          </TextField>
          <TextField select label='Product' size='small' value={productId ?? ''} sx={{ minWidth: 180 }}
            slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}
            onChange={(event) => { setProductId(event.target.value ? Number(event.target.value) : undefined); setRunId('') }}>
            <MenuItem value=''>All products</MenuItem>
            {data?.products.map((product) => <MenuItem key={product.id} value={product.id}>{product.name}</MenuItem>)}
          </TextField>
          {!daily && productId !== undefined && (
            <Stack>
              <TextField select label='Forecast run' size='small' value={runId} disabled={loading} sx={{ minWidth: 170 }}
                slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}
                helperText={onlyRecommended && !loading && data && !runs.length ? 'No runs have recommendations for this product.' : undefined}
                onChange={(event) => setRunId(event.target.value)}>
                <MenuItem value=''>No forecast overlay</MenuItem>
                {runs.map((run) => <MenuItem key={run.id} value={run.id}>{formatDay(run.date)} · {run.id.slice(0, 8)}</MenuItem>)}
              </TextField>
              <FormControlLabel label='Has recommendations' sx={{ ml: 0 }} control={
                <Checkbox size='small' checked={onlyRecommended} disabled={loading}
                  onChange={(_, checked) => {
                    setOnlyRecommended(checked)
                    if (checked && runId && !runs.some((run) => run.id === runId && run.has_recommendations)) setRunId('')
                  }} />
              } />
            </Stack>
          )}
        </Stack>
      </Stack>
      <Stack component='form' direction='row' alignItems='center' gap={1.5} useFlexGap flexWrap='wrap' sx={{ mb: 1 }}
        onSubmit={(event) => {
          event.preventDefault()
          setRange({ date_from: dateFrom, date_to: dateTo })
        }}>
        <TextField label='From' type='date' size='small' required value={dateFrom}
          onChange={(event) => setDateFrom(event.target.value)}
          slotProps={{ inputLabel: { shrink: true }, htmlInput: { max: dateTo || undefined } }} />
        <TextField label='To' type='date' size='small' required value={dateTo}
          onChange={(event) => setDateTo(event.target.value)}
          slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: dateFrom || undefined } }} />
        <Button type='submit' size='small' variant='outlined'>Apply dates</Button>
        {(range || dateFrom || dateTo) && <Button type='button' size='small' onClick={resetRange}>Clear dates</Button>}
      </Stack>
      <Typography variant='caption' color='text.secondary' sx={{ display: 'block', mb: 2 }}>
        {daily ? 'Each point is one day. Weeks with orders also show their zero-sale days.'
          : 'Date ranges include the weeks containing the start and end dates.'}
      </Typography>
      {!loading && !error && runId && data && !data.weeks.some((week) => week.forecast !== null) && (
        <Alert severity='info' sx={{ mb: 2 }}>Choose dates within the selected forecast’s period to see its estimates.</Alert>
      )}
      {error ? <Alert severity='error'>{error}</Alert>
        : loading ? <CircularProgress size={24} aria-label='Loading sales' />
          : data?.weeks.length ? <SalesChart weeks={data.weeks} daily={daily} />
            : <Typography variant='body2' color='text.secondary'>
              {range ? 'No sales or forecasts in this date range.' : 'No sales data is available.'}
            </Typography>}
      {data && <Typography variant='body2' color='text.secondary' sx={{ mt: 2 }}>
        Current purchase orders outstanding · {formatQuantity(data.outstanding_units)} units
      </Typography>}
    </Paper>
  )
}
