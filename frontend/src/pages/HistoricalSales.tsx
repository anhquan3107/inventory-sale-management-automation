import SortableHeader from '../components/SortableHeader'
import { useEffect, useState } from 'react'
import {
  Alert, Box, Button, Chip, CircularProgress, IconButton, MenuItem, Stack,
  Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow,
  TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material'
import { FilterAltOutlined, Refresh, RestartAlt } from '@mui/icons-material'
import { historicalSalesApi } from '../api/historical-sales'
import type { HistoricalProduct, HistoricalSalesPage, HistoryQuery, HistorySort, SalesGranularity } from '../api/historical-sales'

import { nextSort } from '../utils/table-sort'

const number = (value: number) => value.toLocaleString()
const displayDate = (value: string | null) => value
  ? new Date(`${value}T00:00:00Z`).toLocaleDateString(undefined, { timeZone: 'UTC', year: 'numeric', month: 'short', day: 'numeric' }) : '-'
const initialFilters = { product: '', from: '', to: '' }
const initialQuery: HistoryQuery = { granularity: 'daily', limit: 25, offset: 0, sort_by: 'period', sort_direction: 'desc' }
const errorText = (error: unknown) => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : 'Could not load historical sales. Please try again.'
}

export default function HistoricalSales() {
  const [products, setProducts] = useState<HistoricalProduct[]>([])
  const [data, setData] = useState<HistoricalSalesPage | null>(null)
  const [filters, setFilters] = useState(initialFilters)
  const [query, setQuery] = useState<HistoryQuery>(initialQuery)
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [productError, setProductError] = useState('')

  useEffect(() => {
    let active = true
    historicalSalesApi.products().then((rows) => {
      if (active) { setProducts(rows); setProductError('') }
    }).catch((reason) => { if (active) setProductError(errorText(reason)) })
    return () => { active = false }
  }, [refresh])

  useEffect(() => {
    let active = true
    historicalSalesApi.list(query).then((result) => {
      if (active) { setData(result); setError(''); setLoading(false) }
    }).catch((reason) => {
      if (active) { setError(errorText(reason)); setData(null); setLoading(false) }
    })
    return () => { active = false }
  }, [query, refresh])

  const changeQuery = (next: HistoryQuery) => {
    setLoading(true)
    setError('')
    setQuery(next)
  }
  const sortHeaders = {
    sort: query.sort_by && query.sort_direction ? { sort_by: query.sort_by, sort_direction: query.sort_direction } : undefined,
    onSort: (column: HistorySort) => changeQuery({ ...query, ...nextSort(sortHeaders.sort, column), offset: 0 }),
  }
  const apply = () => {
    if (filters.from && filters.to && filters.from > filters.to) {
      setError('Start date must be on or before end date.')
      return
    }
    changeQuery({ ...query, offset: 0, product_id: filters.product ? Number(filters.product) : undefined,
      date_from: filters.from || undefined, date_to: filters.to || undefined })
  }
  const selected = products.find((product) => product.product_id === query.product_id)
  const summary = data?.summary
  const metrics = [
    ['Units sold', summary?.total_units], ['Products', summary?.products],
    ['Daily observations', summary?.daily_records], ['Calendar days', summary?.calendar_days],
  ] as const

  return <Box>
    <Stack direction='row' justifyContent='space-between' alignItems='center' sx={{ mb: 2 }}>
      <Box sx={{ minWidth: 0 }}>
        <Typography variant='h6' component='h2' sx={{ fontWeight: 700 }}>M5 sales trends</Typography>
        <Typography variant='body2' color='text.secondary'>M5 / {selected?.store_id ?? [...new Set(products.map((p) => p.store_id))].filter(Boolean).join(', ')}</Typography>
      </Box>
      <Tooltip title='Refresh historical sales'><IconButton aria-label='Refresh historical sales' onClick={() => {
        setLoading(true); setRefresh((value) => value + 1)
      }}><Refresh /></IconButton></Tooltip>
    </Stack>

    {(error || productError) && <Alert severity='error' sx={{ mb: 2 }}>{error || productError}</Alert>}
    <Box component='form' onSubmit={(event) => { event.preventDefault(); apply() }}
      sx={{ display: 'grid', gridTemplateColumns: { xs: 'minmax(0, 1fr)', sm: 'repeat(2, minmax(0, 1fr))', lg: 'minmax(220px, 2fr) repeat(2, minmax(150px, 1fr)) auto' }, gap: 1.5, mb: 2 }}>
      <TextField select fullWidth size='small' label='Product' value={filters.product}
        slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}
        sx={{ minWidth: 0, '& .MuiSelect-select': { overflow: 'hidden', textOverflow: 'ellipsis' } }}
        onChange={(event) => setFilters({ ...filters, product: event.target.value })}>
        <MenuItem value=''>All M5 products</MenuItem>
        {products.map((product) => <MenuItem key={product.product_id} value={String(product.product_id)}>{product.item_id ?? product.product_name} / {product.store_id}</MenuItem>)}
      </TextField>
      <TextField size='small' label='Start date' type='date' fullWidth value={filters.from}
        slotProps={{ inputLabel: { shrink: true } }} onChange={(event) => setFilters({ ...filters, from: event.target.value })} />
      <TextField size='small' label='End date' type='date' fullWidth value={filters.to}
        slotProps={{ inputLabel: { shrink: true } }} onChange={(event) => setFilters({ ...filters, to: event.target.value })} />
      <Stack direction='row' spacing={1} alignItems='center'>
        <Button type='submit' variant='contained' startIcon={<FilterAltOutlined />} disabled={loading}>Apply</Button>
        <Tooltip title='Reset filters'><IconButton aria-label='Reset filters' onClick={() => {
          setFilters(initialFilters); changeQuery({ ...initialQuery, granularity: query.granularity })
        }}><RestartAlt /></IconButton></Tooltip>
      </Stack>
    </Box>

    <Box sx={{ borderTop: '1px solid #dce1e5', borderBottom: '1px solid #dce1e5', py: 2, mb: 2,
      display: 'grid', gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', md: 'repeat(4, minmax(0, 1fr))' }, gap: 2 }}>
      {metrics.map(([label, value]) => <Box key={label}>
        <Typography variant='body2' color='text.secondary'>{label}</Typography>
        <Typography variant='h6' sx={{ fontWeight: 700, color: label === 'Units sold' ? '#167354' : 'text.primary' }}>{loading ? '-' : value === undefined ? '-' : number(value)}</Typography>
      </Box>)}
    </Box>

    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} justifyContent='space-between' sx={{ mb: 1.5 }}>
      <ToggleButtonGroup size='small' exclusive value={query.granularity} aria-label='Sales period'
        onChange={(_, value: SalesGranularity | null) => { if (value) changeQuery({ ...query, granularity: value, offset: 0 }) }}>
        <ToggleButton value='daily'>Daily</ToggleButton><ToggleButton value='weekly'>Weekly</ToggleButton><ToggleButton value='monthly'>Monthly</ToggleButton>
      </ToggleButtonGroup>
      <Typography variant='body2' color='text.secondary' sx={{ alignSelf: { sm: 'center' } }}>
        {summary?.observed_from ? `${displayDate(summary.observed_from)} - ${displayDate(summary.observed_through)}` : 'No observation dates'}
      </Typography>
    </Stack>

    <TableContainer sx={{ backgroundColor: 'white', borderTop: '1px solid #dce1e5' }}>
      <Table size='small' aria-label='Historical sales' sx={{ minWidth: { xs: 0, sm: 680 }, tableLayout: { xs: 'fixed', sm: 'auto' } }}>
        <TableHead><TableRow><SortableHeader {...sortHeaders} column='period' sx={{ width: { xs: 100, sm: 'auto' } }}>Period</SortableHeader><SortableHeader {...sortHeaders} column='product'>Product</SortableHeader>
          <SortableHeader {...sortHeaders} column='quantity' align='right' sx={{ width: { xs: 70, sm: 'auto' } }}>Units sold</SortableHeader><SortableHeader {...sortHeaders} column='observed_days' align='right' sx={{ display: { xs: 'none', sm: 'table-cell' } }}>Observed days</SortableHeader><SortableHeader {...sortHeaders} column='coverage' sx={{ display: { xs: 'none', sm: 'table-cell' } }}>Coverage</SortableHeader>
        </TableRow></TableHead>
        <TableBody>
          {loading ? <TableRow><TableCell colSpan={5} align='center' sx={{ height: 180 }}><CircularProgress size={26} aria-label='Loading historical sales' /></TableCell></TableRow>
            : !data?.items.length ? <TableRow><TableCell colSpan={5} sx={{ py: 5 }} align='center'>No historical sales found for these filters.</TableCell></TableRow>
              : data.items.map((row) => <TableRow hover key={`${row.product_id}-${row.period_start}`}>
                <TableCell sx={{ whiteSpace: { sm: 'nowrap' } }}>{displayDate(row.period_start)}{query.granularity !== 'daily' && <Typography variant='caption' display='block' color='text.secondary'>to {displayDate(row.period_end)}</Typography>}
                  {row.is_partial && <Typography variant='caption' color='warning.main' sx={{ display: { xs: 'block', sm: 'none' } }}>Partial period</Typography>}
                </TableCell>
                <TableCell sx={{ overflowWrap: 'anywhere' }}><Typography variant='body2'>{row.product_name}</Typography><Typography variant='caption' color='text.secondary' sx={{ overflowWrap: 'anywhere', display: { xs: 'none', sm: 'block' } }}>{row.product_sku}</Typography></TableCell>
                <TableCell align='right' sx={{ fontVariantNumeric: 'tabular-nums', fontWeight: 600 }}>{number(row.quantity)}</TableCell>
                <TableCell align='right' sx={{ display: { xs: 'none', sm: 'table-cell' } }}>{row.observed_days}</TableCell>
                <TableCell sx={{ display: { xs: 'none', sm: 'table-cell' } }}><Tooltip title={`Observed ${displayDate(row.observed_from)} to ${displayDate(row.observed_through)}`}>
                  <Chip size='small' variant='outlined' color={row.is_partial ? 'warning' : 'success'} label={row.is_partial ? 'Partial period' : 'Complete'} />
                </Tooltip></TableCell>
              </TableRow>)}
        </TableBody>
      </Table>
    </TableContainer>
    <TablePagination component='div' count={loading ? 0 : data?.total ?? 0} page={loading ? 0 : Math.floor(query.offset / query.limit)}
      rowsPerPage={query.limit} rowsPerPageOptions={[25, 50, 100]} labelRowsPerPage='Rows'
      onPageChange={(_, page) => changeQuery({ ...query, offset: page * query.limit })}
      onRowsPerPageChange={(event) => changeQuery({ ...query, limit: Number(event.target.value), offset: 0 })}
      sx={{ '& .MuiTablePagination-toolbar': { px: 0, flexWrap: 'wrap' }, '& .MuiTablePagination-spacer': { display: { xs: 'none', sm: 'block' } } }} />
  </Box>
}
