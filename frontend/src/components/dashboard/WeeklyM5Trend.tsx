import { useEffect, useState } from 'react'
import { Alert, Box, Checkbox, CircularProgress, FormControlLabel, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material'
import { dashboardApi } from '../../api/dashboard'
import { apiErrorMessage } from '../../api/errors'
import type { WeeklyM5Trend } from '../../types/dashboard'
import { dateAtUtc, formatDay, formatQuantity } from '../../utils/format'

const shortDate = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' })
const chartWidth = 760
const chartHeight = 235
const chartLeft = 56
const chartRight = 730
const chartTop = 12
const chartBottom = 200

function WeeklyChart({ weeks }: { weeks: WeeklyM5Trend['weeks'] }) {
  const start = dateAtUtc(weeks[0].week).getTime()
  const end = dateAtUtc(weeks[weeks.length - 1].week).getTime()
  const maxUnits = Math.max(1, ...weeks.flatMap(({ actual, forecast, forecast_upper }) =>
    [actual ?? 0, forecast ?? 0, forecast_upper ?? 0]))
  const step = 10 ** Math.floor(Math.log10(maxUnits / 4))
  const interval = Math.ceil(maxUnits / (4 * step)) * step
  const ticks = [0, 1, 2, 3, 4]
  const x = (day: string) => chartLeft + (chartRight - chartLeft) * (end === start
    ? 0.5 : (dateAtUtc(day).getTime() - start) / (end - start))
  const y = (units: number) => chartBottom - (chartBottom - chartTop) * units / (4 * interval)
  const series = [
    { key: 'actual', label: 'Recorded M5 sales', color: '#177459', dash: undefined },
    { key: 'forecast', label: 'Forecast', color: '#3156a9', dash: '6 5' },
  ] as const
  const visible = series.filter(({ key }) => weeks.some((week) => week[key] !== null))
  const hasForecast = visible.some(({ key }) => key === 'forecast')
  const bounds = weeks.flatMap(({ week, forecast_lower, forecast_upper }) =>
    forecast_lower === null || forecast_upper === null ? []
      : [{ week, x: x(week), lower: y(forecast_lower), upper: y(forecast_upper) }])
  const hasBounds = bounds.length > 0
  const band = [
    ...bounds.map((point) => `${point.x},${point.upper}`),
    ...[...bounds].reverse().map((point) => `${point.x},${point.lower}`),
  ].join(' ')

  return (
    <Box sx={{ minWidth: 0 }}>
      <Stack direction='row' gap={2} useFlexGap flexWrap='wrap' sx={{ mb: 1 }}>
        {visible.map((line) => <Typography key={line.key} variant='caption' sx={{ color: line.color }}>
          {line.dash ? '╌' : '━'} {line.label}
        </Typography>)}
        {hasBounds && <Typography variant='caption' sx={{ color: '#3156a9' }}>▧ Estimated 90% prediction interval</Typography>}
      </Stack>
      <Box sx={{ overflowX: 'auto' }}>
        <Box component='svg' role='img' aria-label='Weekly M5 sales with forecast and prediction interval when available'
          viewBox={`0 0 ${chartWidth} ${chartHeight}`} sx={{ display: 'block', width: '100%', minWidth: 450, fontSize: 12 }}>
          {ticks.map((tick) => (
            <g key={tick}>
              <line x1={chartLeft} x2={chartRight} y1={y(tick * interval)} y2={y(tick * interval)} stroke='#e2e7e5' />
              <text x={chartLeft - 10} y={y(tick * interval) + 4} textAnchor='end' fill='#4b5563'>{formatQuantity(tick * interval)}</text>
            </g>
          ))}
          {weeks.filter((_, index) => index === 0 || index === weeks.length - 1
            || (index % Math.ceil(weeks.length / 5) === 0 && index < weeks.length - 2)).map(({ week }) => (
            <text key={week} x={x(week)} y={chartBottom + 23}
              textAnchor='middle' fill='#4b5563'>{shortDate.format(dateAtUtc(week))}</text>
          ))}
          {bounds.length > 1 && <polygon points={band} fill='#3156a9' fillOpacity={0.15} stroke='#3156a9' strokeOpacity={0.35} />}
          {bounds.length === 1 && <g stroke='#3156a9' strokeOpacity={0.55}>
            <line x1={bounds[0].x} x2={bounds[0].x} y1={bounds[0].upper} y2={bounds[0].lower} />
            {[bounds[0].upper, bounds[0].lower].map((value, index) => (
              <line key={index} x1={bounds[0].x - 5} x2={bounds[0].x + 5} y1={value} y2={value} />
            ))}
          </g>}
          {visible.map(({ key, color, dash, label }) => {
            const points = weeks.flatMap((row) => row[key] === null ? [] : [{ x: x(row.week), y: y(row[key]), week: row.week, units: row[key] }])
            return <g key={key}>
              <polyline points={points.map((point) => `${point.x},${point.y}`).join(' ')} fill='none'
                stroke={color} strokeWidth={2.5} strokeDasharray={dash} strokeLinejoin='round' />
              {points.map((point) => <circle key={point.week} cx={point.x} cy={point.y} r={3} fill={color}>
                <title>{formatDay(point.week)} · {label} · {formatQuantity(point.units)} units</title>
              </circle>)}
            </g>
          })}
        </Box>
      </Box>
      <Box component='details' sx={{ mt: 1, fontSize: '0.875rem' }}>
        <summary>Weekly values</summary>
        <Box component='table' sx={{ mt: 1, width: '100%', textAlign: 'left' }}>
          <thead><tr>
            <th scope='col'>Week of</th><th scope='col'>Units sold</th>
            {hasForecast && <th scope='col'>Forecast units</th>}
            {hasBounds && <><th scope='col'>Lower bound</th><th scope='col'>Upper bound</th></>}
          </tr></thead>
          <tbody>{weeks.map(({ week, actual, forecast, forecast_lower, forecast_upper }) => (
            <tr key={week}>
              <th scope='row'>{formatDay(week)}</th><td>{actual === null ? '—' : formatQuantity(actual)}</td>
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
  )
}

export default function WeeklyM5Chart({ refresh }: { refresh: number }) {
  const [productId, setProductId] = useState<number>()
  const [runId, setRunId] = useState('')
  const [onlyRecommended, setOnlyRecommended] = useState(false)
  const [data, setData] = useState<WeeklyM5Trend>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    dashboardApi.m5WeeklyTrend(productId, runId || undefined, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return
        if (onlyRecommended && runId && !result.runs.some((run) => run.id === runId && run.has_recommendations)) {
          setRunId('')
          return
        }
        setData(result)
      })
      .catch((cause) => { if (!controller.signal.aborted) setError(apiErrorMessage(cause, 'Could not load the M5 trend.')) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [productId, runId, refresh, onlyRecommended])

  const runs = data?.runs.filter((run) => !onlyRecommended || run.has_recommendations) ?? []

  return (
    <Paper component='section' elevation={0} sx={{ p: { xs: 2, md: 3 }, borderRadius: 3, mb: 3 }}>
      <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent='space-between' spacing={2} sx={{ mb: 2 }}>
        <Box>
          <Typography variant='h6' component='h2'>Weekly units sold</Typography>
          <Typography variant='body2' color='text.secondary'>Last 12 complete weeks of M5 sales</Typography>
        </Box>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
          <TextField select label='Product' size='small' value={productId ?? ''} sx={{ minWidth: 180 }}
            slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}
            onChange={(event) => { setProductId(event.target.value ? Number(event.target.value) : undefined); setRunId('') }}>
            <MenuItem value=''>All M5 products</MenuItem>
            {data?.products.map((product) => <MenuItem key={product.id} value={product.id}>{product.name}</MenuItem>)}
          </TextField>
          {productId !== undefined && (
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
      {error ? <Alert severity='error'>{error}</Alert>
        : loading ? <CircularProgress size={24} aria-label='Loading weekly sales' />
          : data?.weeks.length ? <WeeklyChart weeks={data.weeks} />
            : <Typography variant='body2' color='text.secondary'>No complete weeks of M5 sales are available.</Typography>}
      {data && <Typography variant='body2' color='text.secondary' sx={{ mt: 2 }}>
        Current purchase orders outstanding · {formatQuantity(data.outstanding_units)} units
      </Typography>}
    </Paper>
  )
}
