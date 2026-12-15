import { useEffect, useState } from 'react'
import { Alert, Box, Button, CircularProgress, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material'
import { Link } from 'react-router-dom'
import { dashboardApi } from '../../api/dashboard'
import { apiErrorMessage } from '../../api/errors'
import type { CurrentStockResponse } from '../../types/dashboard'
import { formatQuantity } from '../../utils/format'

type StockFilter = 'all' | 'low' | 'out'
type StockSort = 'stock-asc' | 'stock-desc' | 'name-asc' | 'name-desc'

const productNames = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

export default function CurrentStock({ refresh }: { refresh: number }) {
  const [data, setData] = useState<CurrentStockResponse>()
  const [filter, setFilter] = useState<StockFilter>('all')
  const [sort, setSort] = useState<StockSort>('name-asc')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    dashboardApi.currentStock(controller.signal)
      .then((result) => { if (!controller.signal.aborted) setData(result) })
      .catch((cause) => { if (!controller.signal.aborted) setError(apiErrorMessage(cause, 'Could not load current inventory.')) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [refresh])

  const items = data?.items ?? []
  const threshold = data?.low_stock_threshold ?? 0
  const statusOf = (units: number) => units <= 0 ? 'out' : units <= threshold ? 'low' : 'in'
  const total = items.reduce((sum, item) => sum + item.current_stock, 0)
  const low = items.filter((item) => statusOf(item.current_stock) === 'low').length
  const out = items.filter((item) => statusOf(item.current_stock) === 'out').length
  const max = items.reduce((highest, item) => Math.max(highest, item.current_stock), 1)
  const visible = items.filter((item) => filter === 'all' || statusOf(item.current_stock) === filter).sort((first, second) => {
    const name = productNames.compare(first.product_name, second.product_name)
    const stock = first.current_stock - second.current_stock
    switch (sort) {
      case 'stock-asc': return stock || name || first.product_id - second.product_id
      case 'stock-desc': return -stock || name || first.product_id - second.product_id
      case 'name-asc': return name || first.product_id - second.product_id
      case 'name-desc': return -name || first.product_id - second.product_id
    }
  })

  return (
    <Paper component='section' elevation={0} aria-labelledby='current-stock-heading'
      sx={{ mb: 3, p: { xs: 2, md: 3 }, borderRadius: 3 }}>
      <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent='space-between' spacing={1.5} sx={{ mb: 2 }}>
        <Box>
          <Typography id='current-stock-heading' variant='h6' component='h2'>Current inventory</Typography>
          <Typography variant='body2' color='text.secondary'>On-hand balances after recorded sales, deliveries, and adjustments.</Typography>
        </Box>
        <Button component={Link} to='/inventory' size='small' sx={{ alignSelf: 'flex-start' }}>Open inventory</Button>
      </Stack>
      {error ? <Alert severity='error'>{error}</Alert>
        : loading ? <CircularProgress size={24} aria-label='Loading current stock' />
          : items.length === 0 ? <Typography variant='body2' color='text.secondary'>No inventory balances yet.</Typography>
            : (
              <>
                <Stack direction='row' useFlexGap flexWrap='wrap' columnGap={{ xs: 3, md: 5 }} rowGap={1} sx={{ mb: 2 }}>
                  {[
                    { label: 'Units on hand', value: total },
                    { label: `Low-stock products (1–${threshold} units)`, value: low },
                    { label: 'Out-of-stock products', value: out },
                  ].map(({ label, value }) => (
                    <Box key={label}>
                      <Typography variant='h6' fontWeight={700}>{formatQuantity(value)}</Typography>
                      <Typography variant='body2' color='text.secondary'>{label}</Typography>
                    </Box>
                  ))}
                </Stack>
                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ mb: 1.5 }}>
                  <TextField select label='Show products' size='small' value={filter}
                    onChange={(event) => setFilter(event.target.value as StockFilter)} sx={{ minWidth: 180 }}>
                    <MenuItem value='all'>All products</MenuItem>
                    <MenuItem value='low'>Low stock</MenuItem>
                    <MenuItem value='out'>Out of stock</MenuItem>
                  </TextField>
                  <TextField select label='Sort by' size='small' value={sort}
                    onChange={(event) => setSort(event.target.value as StockSort)} sx={{ minWidth: 180 }}>
                    <MenuItem value='stock-asc'>Lowest stock first</MenuItem>
                    <MenuItem value='stock-desc'>Highest stock first</MenuItem>
                    <MenuItem value='name-asc'>Product A–Z</MenuItem>
                    <MenuItem value='name-desc'>Product Z–A</MenuItem>
                  </TextField>
                </Stack>
                {visible.length === 0 ? <Typography variant='body2' color='text.secondary'>No products match this filter.</Typography>
                  : <Box component='ul' aria-label='Current on-hand units by product' sx={{
                    m: 0, p: 0, listStyle: 'none', maxHeight: 420, overflowY: 'auto',
                    borderTop: 1, borderColor: 'divider',
                  }}>
                    {visible.map((item) => {
                      const status = statusOf(item.current_stock)
                      return (
                        <Box component='li' key={item.product_id} sx={{
                          display: 'grid', alignItems: 'center', columnGap: 2, rowGap: 0.75, py: 1, pr: 1,
                          gridTemplateColumns: { xs: 'minmax(0, 1fr) auto', sm: 'minmax(150px, 1fr) 2fr 110px' },
                          borderBottom: 1, borderColor: 'divider',
                        }}>
                          <Typography variant='body2' fontWeight={500}>{item.product_name}</Typography>
                          <Box aria-hidden='true' sx={{
                            gridColumn: { xs: '1 / -1', sm: '2' }, gridRow: { xs: 2, sm: 1 },
                            height: 8, borderRadius: 1, bgcolor: '#e9efed', overflow: 'hidden',
                          }}>
                            <Box sx={{ height: '100%', width: `${Math.max(0, item.current_stock) / max * 100}%`,
                              bgcolor: status === 'low' ? '#9a5b00' : '#177459' }} />
                          </Box>
                          <Box sx={{ gridColumn: { xs: 2, sm: 3 }, gridRow: 1, textAlign: 'right' }}>
                            <Typography variant='body2' fontWeight={700}>{formatQuantity(item.current_stock)} units</Typography>
                            {status !== 'in' && <Typography variant='caption' color={status === 'out' ? 'error.main' : 'text.secondary'}>
                              {status === 'out' ? 'Out of stock' : 'Low stock'}
                            </Typography>}
                          </Box>
                        </Box>
                      )
                    })}
                  </Box>}
              </>
            )}
    </Paper>
  )
}
