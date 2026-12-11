import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Alert, Box, Button, Chip, CircularProgress, IconButton, InputAdornment, MenuItem,
  Stack, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination,
  TableRow, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material'
import Refresh from '@mui/icons-material/Refresh'
import Search from '@mui/icons-material/Search'
import Inventory2Outlined from '@mui/icons-material/Inventory2Outlined'
import { decisionApi } from '../api/decision'
import { apiErrorMessage } from '../api/errors'
import { useAuth } from '../hooks/use-auth'
import type { Recommendation, RecommendationMode, ReviewStatus } from '../types/replenishment'
import RecommendationDetail from '../components/replenishment/RecommendationDetail'
import { formatDay, formatQuantity } from '../utils/format'

type InboxItem = Recommendation & { product_name: string; product_sku: string }
const statuses: { value: ReviewStatus | ''; label: string }[] = [
  { value: 'pending', label: 'Awaiting decision' }, { value: '', label: 'All decisions' },
  { value: 'approved', label: 'Approved' }, { value: 'modified', label: 'Modified' },
  { value: 'rejected', label: 'Rejected' },
]

function priority(item: InboxItem) {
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
  const mode: RecommendationMode = params.get('mode') === 'simulation' ? 'simulation' : 'live'
  const [status, setStatus] = useState<ReviewStatus | ''>('pending')
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<{ key: string; items: InboxItem[]; total: number; error?: string }>()
  const [detail, setDetail] = useState<InboxItem | null>(null)
  const [opening, setOpening] = useState<number | null>(null)
  const [openError, setOpenError] = useState('')
  const key = JSON.stringify([mode, status, query, page, revision])
  const ready = result?.key === key

  useEffect(() => {
    const controller = new AbortController()
    decisionApi.inbox({ mode, status: status || undefined, search: query, limit: 20, offset: page * 20 }, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult({ key, ...data }) })
      .catch((error) => {
        if (!controller.signal.aborted) setResult({ key, items: [], total: 0,
          error: apiErrorMessage(error, 'Recommendations could not be loaded.') })
      })
    return () => controller.abort()
  }, [key, mode, status, query, page])

  async function open(item: InboxItem) {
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
          <Typography variant='body2' color='text.secondary' sx={{ mt: 0.5 }}>Review queue</Typography></Box>
        <Tooltip title='Refresh recommendations'><IconButton aria-label='Refresh recommendations'
          onClick={() => setRevision((value) => value + 1)}><Refresh /></IconButton></Tooltip>
      </Stack>
      <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} sx={{ pb: 2, borderBottom: 1, borderColor: 'divider' }}>
        <ToggleButtonGroup exclusive size='small' value={mode} aria-label='Recommendation environment'
          onChange={(_, value: RecommendationMode | null) => { if (value) { setParams({ mode: value }); setPage(0) } }}>
          <ToggleButton value='live'>Operational</ToggleButton><ToggleButton value='simulation'>Simulations</ToggleButton>
        </ToggleButtonGroup>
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
      {mode === 'simulation' && <Alert severity='info' sx={{ mt: 2 }}>Simulation results only. These decisions are not operational orders.</Alert>}
      {openError && <Alert severity='error' sx={{ mt: 2 }}>{openError}</Alert>}
      {!ready ? <Stack alignItems='center' sx={{ py: 8 }}><CircularProgress size={28} aria-label='Loading decision inbox' /></Stack>
        : result.error ? <Alert severity='error' sx={{ mt: 2 }} action={<Button color='inherit' onClick={() => setRevision((value) => value + 1)}>Retry</Button>}>{result.error}</Alert>
        : result.items.length === 0 ? <Stack alignItems='center' spacing={1.5} sx={{ py: 8, textAlign: 'center' }}>
          <Inventory2Outlined sx={{ fontSize: 36, color: 'text.secondary' }} />
          <Typography variant='h6'>{query ? 'No matching products' : status === 'pending' ? 'No decisions waiting' : 'No saved decisions'}</Typography>
          <Typography variant='body2' color='text.secondary'>
            {query ? 'No recommendations match this product and review status.' : mode === 'live'
              ? 'No operational recommendations match this view.' : 'No simulation recommendations match this view.'}
          </Typography>
          {(query || status !== 'pending') && <Button onClick={() => { setSearch(''); setQuery(''); setStatus('pending'); setPage(0) }}>Reset filters</Button>}
        </Stack> : <>
          <Typography variant='body2' color='text.secondary' sx={{ py: 2 }}>{result.total} {result.total === 1 ? 'recommendation' : 'recommendations'}</Typography>
          <Box sx={{ display: { xs: 'block', md: 'none' }, bgcolor: 'background.paper' }}>
            {result.items.map((item) => {
              const risk = priority(item)
              return <Stack key={item.id} spacing={1.5} sx={{ p: 2, borderBottom: 1, borderColor: 'divider' }}>
                <Box><Typography variant='body2' fontWeight={600}>{item.product_name}</Typography>
                  <Typography variant='caption' color='text.secondary'>{item.product_sku}</Typography></Box>
                <Stack direction='row' spacing={1} useFlexGap flexWrap='wrap' alignItems='center'>
                  <Chip size='small' variant='outlined' label={risk.label} color={risk.color} />
                  <Typography variant='caption' sx={{ textTransform: 'capitalize' }}>{item.status === 'pending' ? 'Awaiting decision' : item.status}</Typography>
                </Stack>
                <Typography variant='body2' color='text.secondary'>Review date: {item.snapshot.decision_date ? formatDay(item.snapshot.decision_date) : 'Unavailable'}</Typography>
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
              <TableHead><TableRow>{['Product', 'Priority', 'Review date', 'Suggested order', 'Status', ''].map((label) =>
                <TableCell key={label} scope='col' align={label === 'Suggested order' ? 'right' : 'left'}>{label}</TableCell>)}</TableRow></TableHead>
              <TableBody>{result.items.map((item) => {
                const risk = priority(item)
                return <TableRow key={item.id} hover>
                  <TableCell component='th' scope='row'><Typography variant='body2' fontWeight={600}>{item.product_name}</Typography>
                    <Typography variant='caption' color='text.secondary'>{item.product_sku}</Typography></TableCell>
                  <TableCell><Chip size='small' variant='outlined' label={risk.label} color={risk.color} /></TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>{item.snapshot.decision_date ? formatDay(item.snapshot.decision_date) : 'Unavailable'}</TableCell>
                  <TableCell align='right' sx={{ whiteSpace: 'nowrap' }}>{formatQuantity(item.suggested_quantity)} units</TableCell>
                  <TableCell sx={{ textTransform: 'capitalize' }}>{item.status === 'pending' ? 'Awaiting decision' : item.status}</TableCell>
                  <TableCell align='right'><Button size='small' disabled={opening !== null} onClick={() => void open(item)}
                    aria-label={`Review ${item.product_name}`}>{opening === item.id ? 'Opening...' : item.status === 'pending' ? 'Review' : 'View'}</Button></TableCell>
                </TableRow>
              })}</TableBody>
            </Table>
          </TableContainer>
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
