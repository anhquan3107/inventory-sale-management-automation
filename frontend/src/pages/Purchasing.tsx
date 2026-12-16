import SortableHeader from '../components/SortableHeader'
import { useTableSort } from '../hooks/use-table-sort'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent,
  DialogTitle, IconButton, MenuItem, Stack, Tab, Table, TableBody, TableCell, TableContainer,
  TableHead, TablePagination, TableRow, Tabs, TextField, Tooltip, Typography,
} from '@mui/material'
import Refresh from '@mui/icons-material/Refresh'
import LocalShippingOutlined from '@mui/icons-material/LocalShippingOutlined'
import { purchasingApi, type PurchaseCandidate, type PurchaseOrder } from '../api/purchasing'
import { apiErrorMessage } from '../api/errors'
import { useAuth } from '../hooks/use-auth'
import { formatDay, formatQuantity, integerInRange, todayUtc } from '../utils/format'

const statusLabels = { draft: 'Draft', ordered: 'Ordered', partially_received: 'Partially received', received: 'Received', cancelled: 'Cancelled' }

function OrderDetail({ order, onClose, onUpdate }: { order: PurchaseOrder; onClose: () => void; onUpdate: (order: PurchaseOrder) => void }) {
  const [action, setAction] = useState<'place' | 'receive' | 'cancel' | null>(null)
  const [supplier, setSupplier] = useState(order.supplier_name ?? '')
  const [expected, setExpected] = useState(order.expected_on ?? todayUtc())
  const [quantity, setQuantity] = useState('')
  const [receivedOn, setReceivedOn] = useState(todayUtc())
  const [reference, setReference] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const retry = useRef<{ signature: string; key: string } | null>(null)
  const outstanding = order.status === 'ordered' || order.status === 'partially_received'

  const deliveries = useTableSort(order.receipts, {
    date: (receipt) => receipt.received_on,
    reference: (receipt) => receipt.reference,
    quantity: (receipt) => receipt.quantity,
  })

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy || !action) return
    if (action === 'receive' && !integerInRange(quantity, 1, order.outstanding_quantity)) {
      setError('Enter whole units, no more than the outstanding quantity.'); return
    }
    setBusy(true); setError('')
    try {
      let updated: PurchaseOrder
      if (action === 'place') updated = await purchasingApi.place(order.id, supplier.trim(), expected)
      else if (action === 'cancel') updated = await purchasingApi.cancel(order.id, reason.trim())
      else {
        const signature = JSON.stringify([order.id, quantity, receivedOn, reference.trim()])
        const key = retry.current?.signature === signature ? retry.current.key : crypto.randomUUID()
        retry.current = { signature, key }
        updated = await purchasingApi.receive(order.id, { request_key: key, quantity: Number(quantity), received_on: receivedOn, reference: reference.trim() })
        retry.current = null; setQuantity(''); setReference('')
      }
      onUpdate(updated); setAction(null)
    } catch (error) {
      setError(apiErrorMessage(error, 'The order could not be updated. Reload the order before retrying if its status changed.'))
    } finally { setBusy(false) }
  }

  return <Dialog open fullWidth maxWidth='md' onClose={busy ? undefined : onClose} aria-labelledby='order-title'>
    <DialogTitle id='order-title'>{order.order_number} <Chip size='small' label={statusLabels[order.status]} sx={{ ml: 1 }} /></DialogTitle>
    <DialogContent dividers><Stack spacing={2}>
      <Box><Typography variant='h6' component='h2'>{order.product_name}</Typography><Typography variant='body2' color='text.secondary'>{order.product_sku}</Typography></Box>
      <Stack direction='row' spacing={3} useFlexGap flexWrap='wrap'>
        <Typography>Ordered: <strong>{formatQuantity(order.quantity)}</strong></Typography>
        <Typography>Received: <strong>{formatQuantity(order.received_quantity)}</strong></Typography>
        <Typography>Outstanding: <strong>{formatQuantity(order.outstanding_quantity)}</strong></Typography>
      </Stack>
      {order.supplier_name && <Typography variant='body2'>Supplier: {order.supplier_name} · Expected {order.expected_on && formatDay(order.expected_on)}</Typography>}
      {order.overdue && <Alert severity='warning'>Delivery overdue. Confirm the arrival date with the supplier.</Alert>}
      {order.is_m5_demo && <Alert severity='info'>M5 demo order. Recording a delivery adds units to current inventory.</Alert>}
      {order.status === 'draft' && <Alert severity='info'>Draft only. No incoming supply or inventory has been added.</Alert>}
      {order.status === 'cancelled' && <Alert severity='info'>{order.cancelled_quantity} remaining units cancelled. {order.cancellation_reason}</Alert>}
      {order.receipts.length > 0 && <Box>
        <Typography variant='subtitle1' component='h3'>Delivery history</Typography>
        <TableContainer><Table size='small' aria-label='Delivery history'><TableHead><TableRow>
          <SortableHeader {...deliveries.headers} column='date'>Received on</SortableHeader><SortableHeader {...deliveries.headers} column='reference'>Delivery reference</SortableHeader><SortableHeader {...deliveries.headers} column='quantity' align='right'>Units added to stock</SortableHeader>
        </TableRow></TableHead><TableBody>{deliveries.rows.map((receipt) => <TableRow key={receipt.id}>
          <TableCell>{formatDay(receipt.received_on)}</TableCell><TableCell sx={{ overflowWrap: 'anywhere' }}>{receipt.reference}</TableCell>
          <TableCell align='right'>{formatQuantity(receipt.quantity)}</TableCell>
        </TableRow>)}</TableBody></Table></TableContainer>
      </Box>}
      {!action && <Stack direction='row' spacing={1} useFlexGap flexWrap='wrap'>
        {order.status === 'draft' && <Button variant='contained' onClick={() => { setAction('place'); setError('') }}>Mark as ordered</Button>}
        {outstanding && <Button variant='contained' onClick={() => { setAction('receive'); setError('') }}>Receive goods</Button>}
        {(outstanding || order.status === 'draft') && <Button color='error' onClick={() => { setAction('cancel'); setError('') }}>Cancel remaining order</Button>}
      </Stack>}
      {action && <Stack component='form' id='purchase-action' onSubmit={submit} spacing={2}>
        <Typography variant='subtitle1'>{action === 'place' ? 'Supplier order' : action === 'receive' ? 'Record physical delivery' : 'Cancel outstanding supply'}</Typography>
        {action === 'place' && <>
          <TextField label='Supplier name' required value={supplier} onChange={(e) => setSupplier(e.target.value)} disabled={busy} slotProps={{ htmlInput: { maxLength: 200 } }} />
          <TextField label='Expected arrival' type='date' required value={expected} onChange={(e) => setExpected(e.target.value)} disabled={busy}
            slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: todayUtc() } }} />
          <Alert severity='info'>{order.is_m5_demo
            ? 'Confirm to record the assumed order in Purchasing.'
            : 'Confirm after placing the order with your supplier. Purchasing only records the order.'}</Alert>
        </>}
        {action === 'receive' && <>
          <TextField label='Units physically received' required value={quantity} onChange={(e) => setQuantity(e.target.value)} disabled={busy} slotProps={{ htmlInput: { inputMode: 'numeric' } }} />
          <TextField label='Delivery date' type='date' required value={receivedOn} onChange={(e) => setReceivedOn(e.target.value)} disabled={busy}
            slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: order.ordered_on ?? undefined, max: todayUtc() } }} />
          <TextField label='Delivery reference' required value={reference} onChange={(e) => setReference(e.target.value)} disabled={busy} slotProps={{ htmlInput: { maxLength: 200 } }} />
          <Alert severity='warning'>Recording this delivery adds the received units to on-hand inventory. Use a unique delivery note reference for each delivery.</Alert>
        </>}
        {action === 'cancel' && <TextField label='Cancellation reason' required multiline minRows={2} value={reason} onChange={(e) => setReason(e.target.value)} disabled={busy} slotProps={{ htmlInput: { maxLength: 2000 } }} />}
      </Stack>}
      {error && <Alert severity='error'>{error}</Alert>}
    </Stack></DialogContent>
    <DialogActions><Button disabled={busy} onClick={onClose}>Close</Button>
      {action && <><Button disabled={busy} onClick={() => setAction(null)}>Back</Button>
        <Button variant='contained' type='submit' form='purchase-action' loading={busy}>
          {action === 'place' ? 'Confirm ordered' : action === 'receive' ? 'Record delivery' : 'Confirm cancellation'}
        </Button></>}
    </DialogActions>
  </Dialog>
}

function Workspace() {
  const [params, setParams] = useSearchParams()
  const approved = params.get('tab') === 'approved'
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(0)
  const [revision, setRevision] = useState(0)
  const [data, setData] = useState<{ key: string; orders: PurchaseOrder[]; candidates: PurchaseCandidate[]; total: number; error?: string }>()
  const [selected, setSelected] = useState<PurchaseOrder | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const key = JSON.stringify([approved, status, page, revision])
  const ready = data?.key === key

  useEffect(() => {
    const controller = new AbortController()
    const request = approved ? purchasingApi.candidates(page * 20, controller.signal) : purchasingApi.orders(status, page * 20, controller.signal)
    request.then((result) => {
      if (!controller.signal.aborted) setData({ key, total: result.total,
        orders: approved ? [] : result.items as PurchaseOrder[], candidates: approved ? result.items as PurchaseCandidate[] : [] })
    }).catch((error) => {
      if (!controller.signal.aborted) setData({ key, total: 0, orders: [], candidates: [], error: apiErrorMessage(error, 'Purchasing could not be loaded.') })
    })
    return () => controller.abort()
  }, [key, approved, status, page])

  async function open(order: PurchaseOrder) {
    setBusy(true); setError('')
    try { setSelected(await purchasingApi.order(order.id)) }
    catch (error) { setError(apiErrorMessage(error, 'Could not open the order.')) }
    finally { setBusy(false) }
  }
  async function draft(candidate: PurchaseCandidate) {
    setBusy(true); setError('')
    try {
      const order = await purchasingApi.draft(candidate.recommendation_id)
      setSelected(order); setNotice(`${order.order_number} ready. Status: ${statusLabels[order.status]}.`)
      setPage(0); setRevision((value) => value + 1)
    } catch (error) { setError(apiErrorMessage(error, 'Could not create the order draft.')) }
    finally { setBusy(false) }
  }

  return <Box>
    <Stack direction='row' justifyContent='space-between' alignItems='center' sx={{ mb: 2 }}>
      <Typography component='h1' variant='h5'>Purchasing</Typography>
      <Tooltip title='Refresh purchasing'><IconButton aria-label='Refresh purchasing' onClick={() => setRevision((value) => value + 1)}><Refresh /></IconButton></Tooltip>
    </Stack>
    <Tabs variant='scrollable' scrollButtons='auto' value={approved ? 'approved' : 'orders'} onChange={(_, value) => { setParams(value === 'approved' ? { tab: 'approved' } : {}); setPage(0) }}>
      <Tab label='Purchase orders' value='orders' /><Tab label='Approved requirements' value='approved' />
    </Tabs>
    {!approved && <TextField select label='Order status' size='small' value={status} sx={{ my: 2, minWidth: 220 }} onChange={(e) => { setStatus(e.target.value); setPage(0) }}
      slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}>
      <MenuItem value=''>All orders</MenuItem>{Object.entries(statusLabels).map(([value, label]) => <MenuItem key={value} value={value}>{label}</MenuItem>)}
    </TextField>}
    {notice && <Alert severity='success' sx={{ my: 2 }} onClose={() => setNotice('')}>{notice}</Alert>}
    {error && <Alert severity='error' sx={{ my: 2 }}>{error}</Alert>}
    {!ready ? <Stack alignItems='center' sx={{ py: 8 }}><CircularProgress aria-label='Loading purchasing' /></Stack>
      : data.error ? <Alert severity='error' sx={{ my: 2 }} action={<Button onClick={() => setRevision((value) => value + 1)}>Retry</Button>}>{data.error}</Alert>
      : data.total === 0 ? <Stack alignItems='center' spacing={2} sx={{ py: 8 }}><LocalShippingOutlined sx={{ fontSize: 36 }} />
        <Typography>{approved ? 'No approved requirements awaiting purchase' : 'No orders match this view'}</Typography></Stack>
      : approved ? <Stack divider={<Box sx={{ borderBottom: 1, borderColor: 'divider' }} />}>
        {data.candidates.map((candidate) => <Stack key={candidate.recommendation_id} direction={{ xs: 'column', sm: 'row' }} justifyContent='space-between' spacing={2} sx={{ py: 2 }}>
          <Box><Typography fontWeight={600}>{candidate.product_name}</Typography><Typography variant='body2'>{formatQuantity(candidate.quantity)} approved units · {formatDay(candidate.decision_date)}{candidate.is_m5_demo && ' · M5 demo'}</Typography>
            {candidate.block_reason && <Typography variant='body2' color='error'>{candidate.block_reason}</Typography>}</Box>
          <Button disabled={busy || !!candidate.block_reason} onClick={() => void draft(candidate)}>{candidate.is_m5_demo ? 'Create demo draft' : 'Create order draft'}</Button>
        </Stack>)}
      </Stack> : <Stack divider={<Box sx={{ borderBottom: 1, borderColor: 'divider' }} />}>
        {data.orders.map((order) => <Stack key={order.id} direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }} justifyContent='space-between' sx={{ py: 2 }}>
          <Box sx={{ minWidth: 0, flex: 1 }}><Typography fontWeight={600}>{order.order_number} · {order.product_name}{order.is_m5_demo && ' · M5 demo'}</Typography>
            <Typography variant='body2' color='text.secondary'>{order.supplier_name ?? 'Supplier not assigned'}{order.expected_on && ` · Expected ${formatDay(order.expected_on)}`}</Typography></Box>
          <Box><Chip size='small' label={statusLabels[order.status]} />{order.overdue && <Chip size='small' color='warning' label='Overdue' sx={{ ml: 1 }} />}</Box>
          <Typography variant='body2'>{order.received_quantity} received / {order.quantity} ordered<br />{order.outstanding_quantity} outstanding</Typography>
          <Button disabled={busy} aria-label={`Open ${order.order_number}`} onClick={() => void open(order)}>Open order</Button>
        </Stack>)}
      </Stack>}
    {ready && !data.error && data.total > 0 && <TablePagination component='div' count={data.total} page={page} rowsPerPage={20} rowsPerPageOptions={[20]} onPageChange={(_, value) => setPage(value)} />}
    {selected && <OrderDetail key={selected.id} order={selected} onClose={() => setSelected(null)} onUpdate={(updated) => {
      setSelected(updated); setNotice(`${updated.order_number}: ${statusLabels[updated.status]}. ${updated.received_quantity} units received.`)
      setPage(0); setRevision((value) => value + 1)
    }} />}
  </Box>
}

export default function Purchasing() {
  const { user } = useAuth()
  return user?.role === 'admin' ? <Workspace /> : <Alert severity='error'>Purchasing requires administrator access.</Alert>
}
