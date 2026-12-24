import SortableHeader from '../components/SortableHeader'
import { useTableSort } from '../hooks/use-table-sort'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent,
  DialogTitle, MenuItem, Paper, Stack, Tab, Table, TableBody, TableCell, TableContainer,
  TableHead, TablePagination, TableRow, Tabs, TextField, Typography,
} from '@mui/material'
import Refresh from '@mui/icons-material/Refresh'
import LocalShippingOutlined from '@mui/icons-material/LocalShippingOutlined'
import { purchasingApi, type PurchaseCandidate, type PurchaseOrder } from '../api/purchasing'
import { apiErrorMessage } from '../api/errors'
import { useAuth } from '../hooks/use-auth'
import { formatDay, formatQuantity, integerInRange, todayUtc } from '../utils/format'

const statusLabels = { draft: 'Draft', ordered: 'Ordered', partially_received: 'Partially received', received: 'Received', cancelled: 'Cancelled' }
const panelSx = { borderRadius: 3, minWidth: 0 }
const orderDetailColumnSx = { display: { xs: 'none', lg: 'table-cell' } }

function OrderStatus({ order }: { order: PurchaseOrder }) {
  return (
    <Stack direction='row' spacing={0.5} useFlexGap flexWrap='wrap'>
      <Chip size='small' label={statusLabels[order.status]}
        color={order.status === 'received' ? 'success' : 'default'} variant='outlined' />
      {order.overdue && <Chip size='small' color='warning' label='Overdue' />}
    </Stack>
  )
}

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
    <DialogTitle id='order-title'>
      <Stack direction='row' alignItems='center' spacing={1} useFlexGap flexWrap='wrap'>
        {order.order_number}
        <OrderStatus order={order} />
      </Stack>
    </DialogTitle>
    <DialogContent dividers><Stack spacing={2}>
      <Box><Typography variant='h6' component='h2'>{order.product_name}</Typography><Typography variant='body2' color='text.secondary'>{order.product_sku}</Typography></Box>
      <Box component='dl' sx={{
        m: 0, p: 1.5, bgcolor: 'background.default', borderRadius: 1,
        display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(80px, 1fr))', gap: 1,
      }}>
        {([
          ['Ordered', order.quantity],
          ['Received', order.received_quantity],
          ['Outstanding', order.outstanding_quantity],
        ] as const).map(([label, units]) => (
          <Box key={label}>
            <Typography component='dt' variant='body2' color='text.secondary'>{label}</Typography>
            <Typography component='dd' variant='h6' sx={{ m: 0, overflowWrap: 'anywhere' }}>
              {formatQuantity(units)}
            </Typography>
          </Box>
        ))}
      </Box>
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

  const tab = approved ? 'approved' : 'orders'
  const refresh = () => setRevision((value) => value + 1)

  return (
    <Stack spacing={2}>
      <Paper elevation={0} sx={panelSx}>
        <Stack direction='row' alignItems='center' justifyContent='space-between' spacing={1}
          sx={{ px: { xs: 2, sm: 3 }, pt: { xs: 2, sm: 2.5 }, pb: 1 }}>
          <Typography component='h1' variant='h5'>Purchasing</Typography>
          <Button variant='outlined' size='small' startIcon={<Refresh />} onClick={refresh}>
            Refresh
          </Button>
        </Stack>
        <Tabs variant='scrollable' scrollButtons='auto' aria-label='Purchasing views' value={tab}
          sx={{ px: { xs: 0, sm: 2 }, '& .MuiTab-root': { px: { xs: 1.5, sm: 2 } } }}
          onChange={(_, value) => {
            setParams(value === 'approved' ? { tab: 'approved' } : {}, { preventScrollReset: true })
            setPage(0)
          }}>
          <Tab label='Purchase orders' value='orders' id='purchasing-tab-orders' aria-controls='purchasing-panel-orders' />
          <Tab label='Approved requirements' value='approved' id='purchasing-tab-approved' aria-controls='purchasing-panel-approved' />
        </Tabs>
      </Paper>

      {notice && <Alert severity='success' onClose={() => setNotice('')}>{notice}</Alert>}
      {error && <Alert severity='error'>{error}</Alert>}

      <Paper elevation={0} sx={panelSx} role='tabpanel'
        id={`purchasing-panel-${tab}`} aria-labelledby={`purchasing-tab-${tab}`}>
        {!approved && (
          <Box sx={{ px: { xs: 2, sm: 3 }, py: 2 }}>
            <TextField select label='Order status' size='small' value={status}
              sx={{ width: { xs: '100%', sm: 220 } }}
              onChange={(e) => { setStatus(e.target.value); setPage(0) }}
              slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}>
              <MenuItem value=''>All orders</MenuItem>
              {Object.entries(statusLabels).map(([value, label]) => (
                <MenuItem key={value} value={value}>{label}</MenuItem>
              ))}
            </TextField>
          </Box>
        )}

        {!ready ? (
          <Stack alignItems='center' sx={{ py: 6 }}>
            <CircularProgress size={28} aria-label='Loading purchasing' />
          </Stack>
        ) : data.error ? (
          <Alert severity='error' sx={{ mx: 2, mb: 2, mt: approved ? 2 : 0 }}
            action={<Button size='small' color='inherit' onClick={refresh}>Retry</Button>}>
            {data.error}
          </Alert>
        ) : data.total === 0 ? (
          <Stack alignItems='center' spacing={1} sx={{ py: 6, px: 2, color: 'text.secondary', textAlign: 'center' }}>
            <LocalShippingOutlined sx={{ fontSize: 32 }} />
            <Typography>{approved ? 'No approved requirements awaiting purchase' : 'No orders match this view'}</Typography>
          </Stack>
        ) : (
          <TableContainer sx={{ borderTopLeftRadius: approved ? 'inherit' : 0, borderTopRightRadius: approved ? 'inherit' : 0 }}>
            {approved ? (
              <Table aria-label='Approved requirements'>
                <TableHead>
                  <TableRow>
                    <TableCell>Product</TableCell>
                    <TableCell sx={orderDetailColumnSx} align='right'>Approved units</TableCell>
                    <TableCell sx={orderDetailColumnSx}>Decision date</TableCell>
                    <TableCell align='right'>Action</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {data.candidates.map((candidate) => (
                    <TableRow key={candidate.recommendation_id} hover>
                      <TableCell sx={{ overflowWrap: 'anywhere' }}>
                        <Typography variant='body2' fontWeight={600}>{candidate.product_name}</Typography>
                        <Typography variant='body2' color='text.secondary'>{candidate.product_sku}</Typography>
                        <Typography variant='body2' color='text.secondary' sx={{ display: { lg: 'none' } }}>
                          {formatQuantity(candidate.quantity)} approved units · {formatDay(candidate.decision_date)}
                        </Typography>
                        {candidate.is_m5_demo && <Chip size='small' label='M5 demo' sx={{ mt: 0.5 }} />}
                        {candidate.block_reason && <Typography variant='body2' color='error' sx={{ mt: 0.5 }}>
                          {candidate.block_reason}
                        </Typography>}
                      </TableCell>
                      <TableCell sx={orderDetailColumnSx} align='right'>{formatQuantity(candidate.quantity)}</TableCell>
                      <TableCell sx={orderDetailColumnSx}>{formatDay(candidate.decision_date)}</TableCell>
                      <TableCell align='right'>
                        <Button size='small' variant='outlined' disabled={busy || !!candidate.block_reason}
                          onClick={() => void draft(candidate)}>
                          {candidate.is_m5_demo ? 'Create demo draft' : 'Create order draft'}
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : (
              <Table aria-label='Purchase orders'>
                <TableHead>
                  <TableRow>
                    <TableCell>Purchase order</TableCell>
                    <TableCell sx={orderDetailColumnSx}>Supplier</TableCell>
                    <TableCell sx={orderDetailColumnSx}>Status</TableCell>
                    <TableCell sx={orderDetailColumnSx} align='right'>Units</TableCell>
                    <TableCell align='right'>Action</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {data.orders.map((order) => {
                    const supplier = (
                      <>
                        <Typography variant='body2'>{order.supplier_name ?? 'Supplier not assigned'}</Typography>
                        {order.expected_on && <Typography variant='body2' color='text.secondary'>
                          Expected {formatDay(order.expected_on)}
                        </Typography>}
                      </>
                    )
                    const quantities = (
                      <>
                        <Typography variant='body2'>
                          {formatQuantity(order.received_quantity)} of {formatQuantity(order.quantity)} received
                        </Typography>
                        <Typography variant='body2' color='text.secondary'>
                          {formatQuantity(order.outstanding_quantity)} outstanding
                        </Typography>
                      </>
                    )

                    return (
                      <TableRow key={order.id} hover>
                        <TableCell sx={{ overflowWrap: 'anywhere' }}>
                          <Stack direction='row' alignItems='center' spacing={0.75} useFlexGap flexWrap='wrap'>
                            <Typography variant='body2' fontWeight={700}>{order.order_number}</Typography>
                            {order.is_m5_demo && <Chip size='small' label='M5 demo' />}
                          </Stack>
                          <Typography variant='body2' color='text.secondary'>{order.product_name}</Typography>
                          <Stack spacing={0.75} sx={{ mt: 1, display: { lg: 'none' } }}>
                            <OrderStatus order={order} />
                            <Box>{supplier}</Box>
                            <Box>{quantities}</Box>
                          </Stack>
                        </TableCell>
                        <TableCell sx={{ ...orderDetailColumnSx, overflowWrap: 'anywhere', maxWidth: 220 }}>
                          {supplier}
                        </TableCell>
                        <TableCell sx={orderDetailColumnSx}><OrderStatus order={order} /></TableCell>
                        <TableCell sx={orderDetailColumnSx} align='right'>{quantities}</TableCell>
                        <TableCell align='right'>
                          <Button size='small' variant='outlined' disabled={busy} aria-label={`Open ${order.order_number}`}
                            onClick={() => void open(order)}>
                            Open order
                          </Button>
                        </TableCell>
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            )}
          </TableContainer>
        )}

        {ready && !data.error && data.total > 0 && (
          <TablePagination component='div' count={data.total} page={page} rowsPerPage={20}
            rowsPerPageOptions={[20]} onPageChange={(_, value) => setPage(value)} />
        )}
      </Paper>

      {selected && <OrderDetail key={selected.id} order={selected} onClose={() => setSelected(null)} onUpdate={(updated) => {
        setSelected(updated)
        setNotice(`${updated.order_number}: ${statusLabels[updated.status]}. ${updated.received_quantity} units received.`)
        setPage(0)
        refresh()
      }} />}
    </Stack>
  )
}

export default function Purchasing() {
  const { user } = useAuth()
  return user?.role === 'admin' ? <Workspace /> : <Alert severity='error'>Purchasing requires administrator access.</Alert>
}
