import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Alert, Box, Button, Chip, CircularProgress, IconButton, InputAdornment, MenuItem,
  Stack, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination,
  TableRow, TableSortLabel, TextField, Tooltip, Typography,
} from '@mui/material'
import Refresh from '@mui/icons-material/Refresh'
import Search from '@mui/icons-material/Search'
import Inventory2Outlined from '@mui/icons-material/Inventory2Outlined'
import { decisionApi } from '../api/decision'
import { apiErrorMessage } from '../api/errors'
import { useAuth } from '../hooks/use-auth'
import type { InboxRecommendation, ReviewStatus } from '../types/replenishment'
import RecommendationDetail from '../components/replenishment/RecommendationDetail'
import { formatDay, formatQuantity } from '../utils/format'

const statuses: { value: ReviewStatus | ''; label: string }[] = [
  { value: 'pending', label: 'Awaiting decision' }, { value: '', label: 'All decisions' },
  { value: 'approved', label: 'Approved' }, { value: 'modified', label: 'Modified' },
  { value: 'rejected', label: 'Rejected' },
]

function priority(item: InboxRecommendation) {
  const diagnostic = item.snapshot.diagnostics
  if (!item.evidence_available) return { label: 'Evidence incomplete', color: 'default' as const }
  if (item.status === 'pending' && !item.allowed_review_actions.some((action) => action !== 'rejected')) {
    return { label: 'Needs new assessment', color: 'warning' as const }
  }
  if (diagnostic?.status === 'available' && diagnostic.shortage_during_lead_time) return { label: 'Urgent shortage', color: 'error' as const }
  if (item.snapshot.result?.stockout_risk) return { label: 'Shortage projected', color: 'warning' as const }
  if (diagnostic?.status === 'available' && (diagnostic.excess_stock_review || diagnostic.zero_demand_stock_review)) {
    return { label: 'Excess stock', color: 'info' as const }
  }
  return { label: item.suggested_quantity ? 'Replenishment' : 'No order needed', color: 'default' as const }
}

function Inbox() {
  const [params, setParams] = useSearchParams()
  const runId = params.get('run_id')?.trim() || undefined
  const [status, setStatus] = useState<ReviewStatus | ''>('pending')
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const [productSort, setProductSort] = useState<'asc' | 'desc'>()
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<{ key: string; items: InboxRecommendation[]; total: number; error?: string }>()
  const [detail, setDetail] = useState<InboxRecommendation | null>(null)
  const [opening, setOpening] = useState<number | null>(null)
  const [openError, setOpenError] = useState('')
  const key = JSON.stringify([runId, status, query, page, revision, productSort])
  const ready = result?.key === key
  const batches = new Map<number, InboxRecommendation[]>()
  for (const item of result?.items ?? []) {
    const batch = batches.get(item.run_ref_id) ?? []
    batch.push(item)
    batches.set(item.run_ref_id, batch)
  }

  useEffect(() => {
    const controller = new AbortController()
    decisionApi.inbox({ run_id: runId, sort_product: productSort, status: status || undefined, search: query, limit: 20, offset: page * 20 }, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult({ key, ...data }) })
      .catch((error) => {
        if (!controller.signal.aborted) setResult({ key, items: [], total: 0,
          error: apiErrorMessage(error, 'Recommendations could not be loaded.') })
      })
    return () => controller.abort()
  }, [key, runId, status, query, page, productSort])

  function toggleProductSort() {
    setProductSort((current) => current === 'asc' ? 'desc' : 'asc')
    setPage(0)
  }

  async function open(item: InboxRecommendation) {
    setOpening(item.id)
    setOpenError('')
    try {
      const current = await decisionApi.recommendation(item.id)
      setDetail({ ...item, ...current })
    } catch (error) {
      setOpenError(apiErrorMessage(error, 'This recommendation could not be opened.'))
    } finally { setOpening(null) }
  }

  return (
    <Box sx={{ maxWidth: 1440, mx: 'auto' }}>
      <Stack direction='row' alignItems='center' justifyContent='space-between' spacing={2} sx={{ mb: 3 }}>
        <Box><Typography variant='h5' component='h1'>Inventory decisions</Typography>
          <Typography variant='body2' color='text.secondary' sx={{ mt: 0.5 }}>Recommendations by forecast run and review date</Typography></Box>
        <Tooltip title='Refresh recommendations'><IconButton aria-label='Refresh recommendations'
          onClick={() => setRevision((value) => value + 1)}><Refresh /></IconButton></Tooltip>
      </Stack>
      <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} sx={{ pb: 2, borderBottom: 1, borderColor: 'divider' }}>
        <TextField select size='small' label='Review status' value={status} sx={{ minWidth: 200 }}
          onChange={(event) => { setStatus(event.target.value as ReviewStatus | ''); setPage(0) }}>
          {statuses.map((option) => <MenuItem key={option.value} value={option.value}>{option.label}</MenuItem>)}
        </TextField>
        <Box component='form' sx={{ flex: 1 }} onSubmit={(event) => { event.preventDefault(); setQuery(search.trim()); setPage(0) }}>
          <TextField fullWidth size='small' label='Find product' value={search} onChange={(event) => setSearch(event.target.value)}
            slotProps={{ htmlInput: { maxLength: 200 }, input: { endAdornment: <InputAdornment position='end'>
              <Tooltip title='Search products'><IconButton type='submit' size='small' aria-label='Search products'><Search /></IconButton></Tooltip>
            </InputAdornment> } }} />
        </Box>
      </Stack>
      <Button size='small' onClick={toggleProductSort} sx={{ display: { xs: 'inline-flex', md: 'none' }, mt: 2 }}>
        Sort by product {productSort === 'asc' ? 'Z–A' : 'A–Z'}
      </Button>
      {runId && <Chip sx={{ mt: 2 }} label={`Forecast run ${runId.slice(0, 8)}`}
        onDelete={() => { setParams({}); setPage(0) }} />}
      {openError && <Alert severity='error' sx={{ mt: 2 }}>{openError}</Alert>}
      {!ready ? <Stack alignItems='center' sx={{ py: 8 }}><CircularProgress size={28} aria-label='Loading decision inbox' /></Stack>
        : result.error ? <Alert severity='error' sx={{ mt: 2 }} action={<Button color='inherit' onClick={() => setRevision((value) => value + 1)}>Retry</Button>}>{result.error}</Alert>
        : result.items.length === 0 ? <Stack alignItems='center' spacing={1.5} sx={{ py: 8, textAlign: 'center' }}>
          <Inventory2Outlined sx={{ fontSize: 36, color: 'text.secondary' }} />
          <Typography variant='h6'>{query ? 'No matching products' : status === 'pending' ? 'No decisions waiting' : 'No saved decisions'}</Typography>
          <Typography variant='body2' color='text.secondary'>
            No recommendations match the current filters.
          </Typography>
          {(query || status !== 'pending') && <Button onClick={() => { setSearch(''); setQuery(''); setStatus('pending'); setPage(0) }}>Reset filters</Button>}
        </Stack> : <>
          <Typography variant='body2' color='text.secondary' sx={{ py: 2 }}>{result.total} {result.total === 1 ? 'recommendation' : 'recommendations'}</Typography>
          <Stack spacing={2}>
            {[...batches].map(([batchId, items]) => {
              const first = items[0]
              const date = first.review_date ?? first.snapshot.decision_date
              return (
                <Box key={batchId} component='section' sx={{ bgcolor: 'background.paper', border: 1, borderColor: 'divider', borderRadius: 2, overflow: 'hidden' }}>
                  <Stack direction='row' alignItems='center' justifyContent='space-between' spacing={1} sx={{ px: 2, py: 1.5, bgcolor: 'action.hover' }}>
                    <Box>
                      <Typography component='h2' variant='subtitle2'>{date ? formatDay(date) : 'Undated review'}</Typography>
                      <Typography variant='caption' color='text.secondary' title={first.run_id ?? undefined}>
                        {first.run_id ? `Forecast run ${first.run_id.slice(0, 8)}` : `Forecast batch #${batchId}`}
                      </Typography>
                    </Box>
                    {first.run_id && !runId && <Button size='small' onClick={() => {
                      setParams({ run_id: first.run_id ?? '' })
                      setPage(0)
                    }}>View batch</Button>}
                  </Stack>
                  <Box sx={{ display: { xs: 'block', md: 'none' }, bgcolor: 'background.paper' }}>
                    {items.map((item) => {
                      const risk = priority(item)
                      return <Stack key={item.id} spacing={1.5} sx={{ p: 2, borderBottom: 1, borderColor: 'divider' }}>
                        <Box><Typography variant='body2' fontWeight={600}>{item.product_name}</Typography>
                          <Typography variant='caption' color='text.secondary'>{item.product_sku}</Typography></Box>
                        <Stack direction='row' spacing={1} useFlexGap flexWrap='wrap' alignItems='center'>
                          <Chip size='small' variant='outlined' label={risk.label} color={risk.color} />
                          <Typography variant='caption' sx={{ textTransform: 'capitalize' }}>{item.status === 'pending' ? 'Awaiting decision' : item.status}</Typography>
                        </Stack>
                        <Stack direction='row' justifyContent='space-between' alignItems='center' spacing={1}>
                          <Typography variant='body2'>{formatQuantity(item.suggested_quantity)} units suggested</Typography>
                          <Button size='small' disabled={opening !== null} onClick={() => void open(item)} aria-label={`Review ${item.product_name}`}>
                            {opening === item.id ? 'Opening...' : item.status === 'pending' ? 'Review' : 'View'}
                          </Button>
                        </Stack>
                      </Stack>
                    })}
                  </Box>
                  <TableContainer sx={{ bgcolor: 'background.paper', display: { xs: 'none', md: 'block' } }}>
                    <Table size='small' sx={{ minWidth: 760 }} aria-label='Manager decision inbox'>
                      <TableHead>
                        <TableRow>
                          <TableCell scope='col' sortDirection={productSort ?? false}>
                            <TableSortLabel active={!!productSort} direction={productSort ?? 'asc'} onClick={toggleProductSort}>
                              Product
                            </TableSortLabel>
                          </TableCell>
                          <TableCell scope='col'>Priority</TableCell>
                          <TableCell scope='col' align='right'>Suggested order</TableCell>
                          <TableCell scope='col'>Status</TableCell>
                          <TableCell scope='col' />
                        </TableRow>
                      </TableHead>
                      <TableBody>{items.map((item) => {
                        const risk = priority(item)
                        return <TableRow key={item.id} hover>
                          <TableCell component='th' scope='row'><Typography variant='body2' fontWeight={600}>{item.product_name}</Typography>
                            <Typography variant='caption' color='text.secondary'>{item.product_sku}</Typography></TableCell>
                          <TableCell><Chip size='small' variant='outlined' label={risk.label} color={risk.color} /></TableCell>
                          <TableCell align='right' sx={{ whiteSpace: 'nowrap' }}>{formatQuantity(item.suggested_quantity)} units</TableCell>
                          <TableCell sx={{ textTransform: 'capitalize' }}>{item.status === 'pending' ? 'Awaiting decision' : item.status}</TableCell>
                          <TableCell align='right'><Button size='small' disabled={opening !== null} onClick={() => void open(item)}
                            aria-label={`Review ${item.product_name}`}>{opening === item.id ? 'Opening...' : item.status === 'pending' ? 'Review' : 'View'}</Button></TableCell>
                        </TableRow>
                      })}</TableBody>
                    </Table>
                  </TableContainer>
                </Box>
              )
            })}
          </Stack>
        </>}
      {ready && !result.error && result.total > 0 && <TablePagination component='div' count={result.total} page={page}
        rowsPerPage={20} rowsPerPageOptions={[20]} onPageChange={(_, value) => setPage(value)} />}
      {detail && <RecommendationDetail key={detail.id} recommendation={detail} productLabel={detail.product_name}
        onClose={() => setDetail(null)} onUpdate={(updated) => { setDetail({ ...detail, ...updated }); setPage(0); setRevision((value) => value + 1) }} />}
    </Box>
  )
}

export default function Decision() {
  const { user } = useAuth()
  return user?.role === 'admin' ? <Inbox /> : <Alert severity='error'>Inventory decisions require administrator access.</Alert>
}
