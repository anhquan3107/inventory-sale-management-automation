import { useState, type FormEvent } from 'react'
import { Alert, Autocomplete, Box, Button, Paper, Stack, TextField, Typography } from '@mui/material'
import type { ProductResponse } from '../../types/product'
import type { ReplenishmentPolicy, SalesCoverage, WeeklyForecast } from '../../types/replenishment'
import { decisionApi } from '../../api/decision'
import { forecastApi } from '../../api/forecast'
import { apiErrorMessage } from '../../api/errors'
import { addDays, formatDay, formatQuantity, isMonday, lastMonday, modelLabel, todayUtc, weekLabel } from '../../utils/format'
import { hasM5StockCoverage, m5StockDate } from '../../utils/m5-scenario'
import CoverageDialog from './CoverageDialog'

interface Props {
  productId: number
  products: ProductResponse[]
  policies: ReplenishmentPolicy[]
  salesCoverage: SalesCoverage[]
  savedRunId?: string
  onRunSaved: (productIds: number[], id: string) => void
  protectionWeeks?: number
  policyDirty: boolean
  coverage?: SalesCoverage
  forecast: WeeklyForecast | null
  onCoverage: (coverage: SalesCoverage) => void
  onForecast: (forecast: WeeklyForecast | null) => void
}

export default function ForecastForm({
  productId, products, policies, salesCoverage, savedRunId, onRunSaved,
  protectionWeeks, policyDirty, coverage, forecast, onCoverage, onForecast,
}: Props) {
  const today = todayUtc()
  const latestCovered = coverage ? addDays(coverage.observed_through, 1) : today
  const latestReview = lastMonday(latestCovered < today ? latestCovered : today)
  const [date, setDate] = useState(hasM5StockCoverage(coverage) ? m5StockDate : latestReview)
  const [runId, setRunId] = useState(savedRunId ?? '')
  const [selectedProducts, setSelectedProducts] = useState<ProductResponse[]>([])
  const [savedRun, setSavedRun] = useState<{ products: number; unavailable: number; includesPlanningProduct: boolean } | null>(null)
  const [busy, setBusy] = useState<'generate' | 'load' | null>(null)
  const [error, setError] = useState('')
  const [coverageOpen, setCoverageOpen] = useState(false)
  const monday = isMonday(date) && date <= today
  const previousSunday = monday ? addDays(date, -1) : ''
  const coveredProducts = new Set(salesCoverage.filter((item) => monday
    && item.observed_from < date && item.observed_through >= previousSunday).map((item) => item.product_id))
  const planningProduct = products.find((item) => item.id === productId)
  const productIds = selectedProducts.length ? selectedProducts.map((item) => item.id) : [productId]
  const includesPlanningProduct = productIds.includes(productId)
  const allCovered = productIds.every((id) => coveredProducts.has(id))
  const canGenerate = allCovered && (!includesPlanningProduct || (!!protectionWeeks && !policyDirty))
  const selectedPolicies = policies.filter((policy) => productIds.includes(policy.product_id))
  const weeklyHorizon = selectedPolicies.length
    ? Math.max(...selectedPolicies.map((policy) => policy.lead_time_weeks + policy.review_interval_weeks))
    : 8
  const issue = forecast?.eligibility.reason

  async function run(action: 'generate' | 'load') {
    if (busy || (action === 'generate' && !canGenerate)) return
    setBusy(action)
    setError('')
    onForecast(null)
    let createdRunId: string | undefined
    try {
      if (action === 'generate') {
        setSavedRun(null)
        const result = await forecastApi.generateForecast(productIds, date, weeklyHorizon)
        createdRunId = result.run_id
        setRunId(result.run_id)
        onRunSaved(productIds, result.run_id)
        if (result.total_products > 1 || !includesPlanningProduct) {
          setSavedRun({ products: result.total_products, unavailable: result.unavailable_series, includesPlanningProduct })
        }
        if (!includesPlanningProduct) return
      }
      const result = await decisionApi.weeklyForecast(productId, createdRunId ?? (runId.trim() || undefined))
      onForecast(result)
      if (result.as_of_date && isMonday(result.as_of_date)) setDate(result.as_of_date)
    } catch (error) {
      const message = apiErrorMessage(error, 'Could not load the weekly forecast. Try again.')
      setError(createdRunId ? `Forecast saved. Use its run ID to reload the evidence. ${message}` : message)
    } finally {
      setBusy(null)
    }
  }

  function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run('generate')
  }

  return (
    <Paper component='section' elevation={0} aria-labelledby='forecast-heading' sx={{ p: 3, borderRadius: 3 }}>
      <Typography id='forecast-heading' variant='h6' component='h2' sx={{ mb: 2 }}>
        Weekly demand forecast
      </Typography>

      <Stack spacing={1.5}>
        <Paper elevation={0} sx={{ p: 2, borderRadius: 2, bgcolor: '#fafafa' }}>
          <Stack direction='row' alignItems='center' justifyContent='space-between' useFlexGap flexWrap='wrap' spacing={1}>
            <Box>
              <Typography variant='body2' color='text.secondary'>Sales coverage</Typography>
              <Typography variant='body1' sx={{ fontWeight: 600 }}>
                {coverage ? `${formatDay(coverage.observed_from)} – ${formatDay(coverage.observed_through)}` : 'No coverage declared'}
              </Typography>
            </Box>
            <Button size='small' variant='outlined' onClick={() => setCoverageOpen(true)} disabled={!!busy}>
              {coverage ? 'Edit coverage' : 'Set coverage'}
            </Button>
          </Stack>
        </Paper>

        <Stack component='form' onSubmit={generate} spacing={1.5}>
          <TextField
            label='Review date (UTC)'
            type='date'
            size='small'
            fullWidth
            required
            value={date}
            onChange={(event) => {
              setDate(event.target.value)
              setError('')
              onForecast(null)
            }}
            disabled={!!busy}
            error={!!date && !monday}
            helperText={date === m5StockDate && hasM5StockCoverage(coverage)
              ? 'Review date for the saved M5 stock simulation.'
              : coverage?.source === 'm5'
              ? `Latest M5 review date: ${formatDay(latestReview)}. Uses sales through the preceding Sunday.`
              : monday ? 'Monday review' : 'Choose a Monday on or before today'}
            slotProps={{ inputLabel: { shrink: true }, htmlInput: { max: today } }}
          />
          {products.length > 1 && (
            <Stack spacing={0.5} alignItems='flex-start'>
              <Autocomplete multiple fullWidth size='small' disabled={!!busy}
                options={products} value={selectedProducts} onChange={(_, selected) => setSelectedProducts(selected)}
                getOptionKey={(item) => item.id} getOptionLabel={(item) => `${item.name} · ${item.sku}`}
                getOptionDisabled={(item) => !coveredProducts.has(item.id)}
                isOptionEqualToValue={(option, value) => option.id === value.id}
                renderInput={(params) => <TextField {...params} label='Forecast products'
                  helperText={selectedProducts.length ? 'Only the selected products will be forecast.'
                    : `Leave blank to forecast only ${planningProduct?.name ?? 'the planning product'}.`} />} />
              <Button type='button' size='small' disabled={!!busy || coveredProducts.size === 0}
                onClick={() => setSelectedProducts(products.filter((item) => coveredProducts.has(item.id)))}>
                Include all covered products
              </Button>
            </Stack>
          )}
          <Button type='submit' variant='outlined' loading={busy === 'generate'} disabled={!!busy || !canGenerate}>
            {productIds.length > 1 ? `Generate forecasts for ${productIds.length} products` : 'Generate forecast for 1 product'}
          </Button>
        </Stack>

        {coverage && monday && !allCovered && (
          <Alert severity='warning'>Choose a Monday with sales coverage for every selected product, or remove products without coverage for this date.</Alert>
        )}

        <Box component='details' sx={{ pt: 1.5, borderTop: 1, borderColor: 'divider' }}>
          <Typography component='summary' variant='body2' sx={{ fontWeight: 600, cursor: 'pointer' }}>
            Use an existing forecast
          </Typography>
          <Stack component='form' spacing={1.5} sx={{ mt: 1.5 }}
            onSubmit={(event) => { event.preventDefault(); void run('load') }}>
            <TextField label='Forecast run ID' size='small' value={runId} disabled={!!busy}
              onChange={(event) => setRunId(event.target.value)} helperText='Leave blank to load the latest run.' />
            <Button type='submit' variant='outlined' disabled={!!busy} loading={busy === 'load'}>Load forecast</Button>
          </Stack>
        </Box>

        {error && <Alert severity='error'>{error}</Alert>}
        {savedRun && (
          <Alert severity={savedRun.unavailable ? 'warning' : 'success'}>
            Forecast saved for {savedRun.products} {savedRun.products === 1 ? 'product' : 'products'}.
            {savedRun.unavailable > 0 && ` Forecasts were unavailable for ${savedRun.unavailable} weekly or monthly series.`}
            {' '}{savedRun.includesPlanningProduct
              ? 'Switch planning products and choose Load forecast to view another product from this run.'
              : 'Choose a product from this run as the Planning product, then select Load forecast.'}
          </Alert>
        )}
        {issue && <Alert severity='warning'>{issue}</Alert>}
        {forecast && !issue && forecast.accuracy && (
          <Alert severity='success' role='status'>
            <Typography variant='body2' sx={{ fontWeight: 600 }}>Evaluated weekly forecast</Typography>
            <Typography variant='body2'>
              {weekLabel(forecast.predictions.length)} · {modelLabel(forecast.accuracy.selected_model)}
              {forecast.accuracy.mae != null && ` · MAE ${formatQuantity(forecast.accuracy.mae)} units`}
            </Typography>
            {forecast.safety_stock?.mode === 'service_level' && (
              <Typography variant='body2'>
                {formatQuantity(forecast.safety_stock.units)} safety stock units at {forecast.safety_stock.service_level}%
                service level · Weekly test RMSE {formatQuantity(forecast.safety_stock.weekly_rmse)} units
              </Typography>
            )}
          </Alert>
        )}
      </Stack>
      {coverageOpen && <CoverageDialog productId={productId} coverage={coverage}
        onSave={onCoverage} onClose={() => setCoverageOpen(false)} />}
    </Paper>
  )
}
