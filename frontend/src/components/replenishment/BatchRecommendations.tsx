import SortableHeader from '../../components/SortableHeader'
import { useTableSort } from '../../hooks/use-table-sort'
import { useEffect, useState } from 'react'
import {
  Alert, Button, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography,
} from '@mui/material'
import { Link } from 'react-router-dom'
import { apiErrorMessage } from '../../api/errors'
import { decisionApi } from '../../api/decision'
import type { ProductResponse } from '../../types/product'
import type { Recommendation, SalesCoverage, WeeklyForecast } from '../../types/replenishment'
import { formatQuantity } from '../../utils/format'
import { hasM5StockCoverage, m5StockDate } from '../../utils/m5-scenario'

interface Props {
  forecast: WeeklyForecast
  products: ProductResponse[]
  coverage: SalesCoverage[]
  policyDirty: boolean
  onSaved: () => void
}

type Result = { recommendation: Recommendation } | { reason: string }

export default function BatchRecommendations({ forecast, products, coverage, policyDirty, onSaved }: Props) {
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useState<Record<number, Result>>({})
  const [stocks, setStocks] = useState<Partial<Record<number, number | null>>>({})
  const productIds = forecast.product_ids
  const singleProduct = productIds.length === 1
  const saved = productIds.filter((id) => results[id] && 'recommendation' in results[id]).length
  const isStockDate = forecast.as_of_date === m5StockDate

  const stockTable = useTableSort(productIds.map((id) => ({
    id,
    name: products.find((item) => item.id === id)?.name ?? `Product #${id}`,
    hasSavedBalance: isStockDate && hasM5StockCoverage(coverage.find((item) => item.product_id === id)),
    stock: stocks[id],
  })), {
    product: (row) => row.name,
    stock: (row) => row.hasSavedBalance ? row.stock : undefined,
  })

  useEffect(() => {
    if (!isStockDate) return
    const controller = new AbortController()
    for (const id of productIds) {
      if (!hasM5StockCoverage(coverage.find((item) => item.product_id === id))) continue
      decisionApi.m5Stock(id, controller.signal)
        .catch(() => null)
        .then((stock) => {
          if (!controller.signal.aborted) setStocks((current) => ({ ...current, [id]: stock }))
        })
    }
    return () => controller.abort()
  }, [coverage, isStockDate, productIds])

  async function generate() {
    if (busy || !isStockDate || policyDirty) return
    setBusy(true)
    let hasSaved = false
    try {
      for (const id of productIds) {
        if (results[id] && 'recommendation' in results[id]) continue
        let result: Result
        try {
          if (!hasM5StockCoverage(coverage.find((item) => item.product_id === id))) {
            throw new Error('The saved M5 stock scenario does not include this product.')
          }
          const recommendation = await decisionApi.generateRecommendation({
            request_key: `m5-batch:${forecast.run_id}:${id}`, product_id: id,
            run_id: forecast.run_id,
          })
          result = { recommendation }
          hasSaved = true
        } catch (error) {
          result = { reason: apiErrorMessage(error, error instanceof Error ? error.message : 'Could not generate a recommendation.') }
        }
        setResults((current) => ({ ...current, [id]: result }))
      }
    } finally {
      setBusy(false)
      if (hasSaved) onSaved()
    }
  }

  return (
    <Paper component='section' elevation={0} sx={{ p: 3, borderRadius: 3 }}>
      <Stack spacing={1.5} alignItems='flex-start'>
        <Typography variant='h6' component='h2'>
          {singleProduct ? 'Order recommendation' : `Recommendations for ${productIds.length} forecast products`}
        </Typography>
        <Typography variant='body2' color='text.secondary'>
          {isStockDate
            ? 'Uses each product’s saved May 16 stock and replenishment policy. Assumes no additional receipts.'
            : 'Use a May 16, 2016 forecast run to generate recommendations from the saved M5 stock balances.'}
        </Typography>
        {policyDirty && <Alert severity='info'>Save or reset policy edits before generating recommendations.</Alert>}
        <Button variant='contained' loading={busy} onClick={() => void generate()}
          disabled={!isStockDate || policyDirty || saved === productIds.length}>
          {Object.keys(results).length
            ? singleProduct ? 'Retry recommendation' : 'Retry remaining recommendations'
            : singleProduct ? 'Generate recommendation' : 'Generate batch recommendations'}
        </Button>
        {Object.keys(results).length > 0 && (
          <Typography variant='body2' role='status'>{saved} of {productIds.length} recommendations saved</Typography>
        )}
        {productIds.map((id) => {
          const result = results[id]
          if (!result || !('reason' in result)) return null
          return (
            <Alert key={id} severity='warning'>
              {products.find((item) => item.id === id)?.name ?? `Product #${id}`} · {result.reason}
            </Alert>
          )
        })}
        <TableContainer>
          <Table size='small' aria-label='On-hand stock by product'>
            <TableHead>
              <TableRow>
                <SortableHeader {...stockTable.headers} column='product'>Product</SortableHeader>
                <SortableHeader {...stockTable.headers} column='stock' align='right'>On hand (units)</SortableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {stockTable.rows.map(({ id, name, stock, hasSavedBalance }) => (
                <TableRow key={id}>
                  <TableCell component='th' scope='row'>{name}</TableCell>
                  <TableCell align='right' sx={{ whiteSpace: 'nowrap' }}>
                    {!hasSavedBalance ? '—' : stock === undefined ? 'Loading…' : stock === null ? 'Unavailable' : formatQuantity(stock)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
        {saved > 0 && <Button component={Link} to={`/decisions?run_id=${encodeURIComponent(forecast.run_id)}`}>Open decision inbox</Button>}
      </Stack>
    </Paper>
  )
}
