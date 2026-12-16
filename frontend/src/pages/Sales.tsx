import { nextSort, type TableSort } from '../utils/table-sort'
import SortableHeader from '../components/SortableHeader'
import { useTableSort } from '../hooks/use-table-sort'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Grid,
  IconButton,
  MenuItem,
  Paper,
  Stack,
  Tab,
  Tabs,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TextField,
  Typography,
} from '@mui/material'
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline'
import { salesApi } from '../api/sales'
import { productsApi } from '../api/products'
import HistoricalSales from './HistoricalSales'
import type { ProductResponse } from '../types/product'
import type {
  CreateSaleItemRequest,
  CreateSaleResponse,
  SaleDetailRead,
  ListSalesParams,
  SalesSort,
  SalesPage as SalesPageResult,
} from '../types/sales'

const toErrorMessage = (error: unknown): string => {
  if (typeof error === 'object' && error !== null && 'response' in error) {
    const response = (error as { response?: { data?: { detail?: string } } })
      .response
    if (response?.data?.detail) {
      return response.data.detail
    }
  }

  if (error instanceof Error) {
    return error.message
  }

  return 'Something went wrong. Please try again.'
}

type SalesTab = 'orders' | 'trends'

function SalesPanel({ tab, active, children }: { tab: SalesTab; active: boolean; children: ReactNode }) {
  const [visited, setVisited] = useState(active)

  useEffect(() => {
    if (active) setVisited(true)
  }, [active])

  return (
    <Box role='tabpanel' id={`sales-panel-${tab}`} aria-labelledby={`sales-tab-${tab}`} hidden={!active}>
      {(active || visited) && children}
    </Box>
  )
}

const Sales = () => {
  const [params, setParams] = useSearchParams()
  const tab: SalesTab = params.get('tab') === 'trends' ? 'trends' : 'orders'
  const requestedOrder = params.get('orderId') ?? ''
  const number = Number(requestedOrder)
  const initialOrderId = Number.isSafeInteger(number) && number > 0 && /^[0-9]+$/.test(requestedOrder)
    ? requestedOrder : ''

  function selectTab(value: SalesTab) {
    const next = new URLSearchParams(params)
    if (value === 'trends') next.set('tab', 'trends')
    else next.delete('tab')
    setParams(next, { preventScrollReset: true })
  }

  return (
    <Box>
      <Paper elevation={0} sx={{ mb: 3, borderRadius: 3 }}>
        <Typography component='h1' variant='h5' sx={{ px: 3, pt: 2.5, pb: 0.5 }}>Sales</Typography>
        <Tabs value={tab} onChange={(_, value: SalesTab) => selectTab(value)}
          aria-label='Sales views' sx={{ px: { xs: 1, sm: 2 } }}>
          <Tab value='orders' label='Orders' id='sales-tab-orders' aria-controls='sales-panel-orders' />
          <Tab value='trends' label='Sales trends' id='sales-tab-trends' aria-controls='sales-panel-trends' />
        </Tabs>
      </Paper>
      <SalesPanel tab='orders' active={tab === 'orders'}>
        <SalesPage key={initialOrderId} initialOrderId={initialOrderId} active={tab === 'orders'} />
      </SalesPanel>
      <SalesPanel tab='trends' active={tab === 'trends'}>
        <HistoricalSales />
      </SalesPanel>
    </Box>
  )
}

const SalesPage = ({ initialOrderId, active }: { initialOrderId: string; active: boolean }) => {
  const [products, setProducts] = useState<ProductResponse[]>([])
  const [salesPage, setSalesPage] = useState<SalesPageResult>({ items: [], total: 0 })
  const [appliedFilters, setAppliedFilters] = useState<ListSalesParams>({})
  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(25)
  const [salesRevision, setSalesRevision] = useState(0)
  const [salesError, setSalesError] = useState('')
  const [loadingSales, setLoadingSales] = useState(true)
  const [creatingSale, setCreatingSale] = useState(false)
  const [lookupLoading, setLookupLoading] = useState(Boolean(initialOrderId))

  const [errorMessage, setErrorMessage] = useState('')
  const [successMessage, setSuccessMessage] = useState('')

  const [salesChannel, setSalesChannel] = useState('OFFLINE')
  const [itemProductId, setItemProductId] = useState('')
  const [itemQuantity, setItemQuantity] = useState('1')
  const [itemUnitPrice, setItemUnitPrice] = useState('')
  const [saleItems, setSaleItems] = useState<CreateSaleItemRequest[]>([])

  const [filterDateFrom, setFilterDateFrom] = useState('')
  const [filterDateTo, setFilterDateTo] = useState('')
  const [filterChannel, setFilterChannel] = useState('')
  const [filterProductId, setFilterProductId] = useState('')
  const [sort, setSort] = useState<TableSort<SalesSort>>({ sort_by: 'id', sort_direction: 'desc' })
  const sortHeaders = {
    sort,
    onSort: (column: SalesSort) => {
      setSort((current) => nextSort(current, column))
      setPage(0)
    },
  }

  const [lookupOrderId, setLookupOrderId] = useState(initialOrderId)
  const [lookupDetail, setLookupDetail] = useState<SaleDetailRead | null>(null)
  const lookupResult = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!initialOrderId) return
    let active = true
    salesApi.getById(Number(initialOrderId)).then((detail) => {
      if (active) setLookupDetail(detail)
    }).catch((error) => {
      if (active) setErrorMessage(toErrorMessage(error))
    }).finally(() => {
      if (active) setLookupLoading(false)
    })
    return () => { active = false }
  }, [initialOrderId])

  useEffect(() => {
    if (active && initialOrderId && lookupDetail?.id === Number(initialOrderId)) {
      lookupResult.current?.scrollIntoView({ block: 'nearest' })
    }
  }, [active, initialOrderId, lookupDetail])

  const productById = useMemo(() => {
    const map = new Map<number, ProductResponse>()
    products.forEach((product) => {
      map.set(product.id, product)
    })
    return map
  }, [products])

  const productName = (id: number) => productById.get(id)?.name ?? `Product #${id}`
  const draft = useTableSort(saleItems.map((item, index) => ({ ...item, index })), {
    product: (item) => productName(item.product_id),
    quantity: (item) => item.quantity,
    price: (item) => item.unit_price,
    total: (item) => item.quantity * item.unit_price,
  })
  const orderLines = useTableSort(lookupDetail?.items ?? [], {
    product: (item) => productName(item.product_id),
    quantity: (item) => item.quantity,
    price: (item) => Number(item.unit_price),
    total: (item) => Number(item.line_total),
  })

  const resetMessages = (): void => {
    setErrorMessage('')
    setSuccessMessage('')
  }

  useEffect(() => {
    const controller = new AbortController()
    setLoadingSales(true)
    setSalesError('')
    salesApi.listPage({
      ...appliedFilters, ...sort, limit: rowsPerPage, offset: page * rowsPerPage,
    }, controller.signal).then((data) => {
      if (controller.signal.aborted) return
      setSalesPage(data)
      const lastPage = Math.max(0, Math.ceil(data.total / rowsPerPage) - 1)
      if (page > lastPage) setPage(lastPage)
    }).catch((error) => {
      if (!controller.signal.aborted) setSalesError(toErrorMessage(error))
    }).finally(() => {
      if (!controller.signal.aborted) setLoadingSales(false)
    })
    return () => controller.abort()
  }, [appliedFilters, page, rowsPerPage, salesRevision, sort])

  useEffect(() => {
    let active = true
    productsApi.list().then((data) => {
      if (active) setProducts(data)
    }).catch((error) => {
      if (active) setErrorMessage(toErrorMessage(error))
    })
    return () => { active = false }
  }, [])

  const handleProductSelectForItem = (productIdValue: string): void => {
    setItemProductId(productIdValue)
    const product = productById.get(Number(productIdValue))
    if (product) {
      setItemUnitPrice(product.unit_price)
    }
  }

  const handleAddItem = (): void => {
    resetMessages()

    const productId = Number(itemProductId)
    const quantity = Number(itemQuantity)
    const unitPrice = Number(itemUnitPrice)

    if (!itemProductId || Number.isNaN(productId)) {
      setErrorMessage('Please select a product for sale item.')
      return
    }

    if (Number.isNaN(quantity) || quantity <= 0) {
      setErrorMessage('Quantity must be greater than 0.')
      return
    }

    if (Number.isNaN(unitPrice) || unitPrice < 0) {
      setErrorMessage('Unit price must be a number greater than or equal to 0.')
      return
    }

    setSaleItems((previous) => [
      ...previous,
      {
        product_id: productId,
        quantity,
        unit_price: unitPrice,
      },
    ])

    setItemProductId('')
    setItemQuantity('1')
    setItemUnitPrice('')
  }

  const handleRemoveItem = (index: number): void => {
    setSaleItems((previous) =>
      previous.filter((_, itemIndex) => itemIndex !== index),
    )
  }

  const handleCreateSale = async (): Promise<void> => {
    resetMessages()

    if (!salesChannel.trim()) {
      setErrorMessage('Sales channel is required.')
      return
    }

    if (saleItems.length === 0) {
      setErrorMessage('Please add at least one sale item.')
      return
    }

    setCreatingSale(true)

    try {
      const response: CreateSaleResponse = await salesApi.create({
        sales_channel: salesChannel.trim().toUpperCase(),
        items: saleItems,
      })

      setSuccessMessage(
        `Sale created successfully. Order #${response.order_id}, total ${response.total_amount}.`,
      )
      setSaleItems([])
      setPage(0)
      setSalesRevision((revision) => revision + 1)
      const detail = await salesApi.getById(response.order_id)
      setLookupOrderId(String(response.order_id))
      setLookupDetail(detail)
    } catch (error) {
      setErrorMessage(toErrorMessage(error))
    } finally {
      setCreatingSale(false)
    }
  }

  const handleApplyFilters = (): void => {
    if (filterDateFrom && filterDateTo && filterDateFrom > filterDateTo) {
      setSalesError('Date From must be on or before Date To.')
      return
    }
    setPage(0)
    setAppliedFilters({
      date_from: filterDateFrom ? new Date(`${filterDateFrom}T00:00:00`).toISOString() : undefined,
      date_to: filterDateTo ? new Date(`${filterDateTo}T23:59:59.999`).toISOString() : undefined,
      sales_channel: filterChannel.trim() || undefined,
      product_id: filterProductId ? Number(filterProductId) : undefined,
    })
  }

  const handleResetFilters = (): void => {
    setFilterDateFrom('')
    setFilterDateTo('')
    setFilterChannel('')
    setFilterProductId('')
    setPage(0)
    setAppliedFilters({})
  }

  const handleLookupSale = async (): Promise<void> => {
    resetMessages()

    const orderId = Number(lookupOrderId)

    if (!lookupOrderId || Number.isNaN(orderId)) {
      setErrorMessage('Please enter a valid order ID.')
      return
    }

    setLookupLoading(true)

    try {
      const detail = await salesApi.getById(orderId)
      setLookupDetail(detail)
    } catch (error) {
      setLookupDetail(null)
      setErrorMessage(toErrorMessage(error))
    } finally {
      setLookupLoading(false)
    }
  }

  return (
    <Box>
      <Stack spacing={2} sx={{ mb: 3 }}>
        {errorMessage && <Alert severity='error'>{errorMessage}</Alert>}
        {successMessage && <Alert severity='success'>{successMessage}</Alert>}
      </Stack>

      <Grid container spacing={3}>
        <Grid size={{ xs: 12, lg: 7 }}>
          <Paper elevation={0} sx={{ p: 3, borderRadius: 3 }}>
            <Typography variant='h6' sx={{ fontWeight: 700, mb: 2 }}>
              Create Sale
            </Typography>

            <Grid container spacing={1.5} sx={{ mb: 2 }}>
              <Grid size={{ xs: 12, md: 3 }}>
                <TextField
                  label='Sales Channel'
                  value={salesChannel}
                  onChange={(event) => setSalesChannel(event.target.value)}
                  fullWidth
                  size='small'
                />
              </Grid>

              <Grid size={{ xs: 12, md: 4 }}>
                <TextField
                  select
                  label='Product'
                  value={itemProductId}
                  onChange={(event) =>
                    handleProductSelectForItem(event.target.value)
                  }
                  fullWidth
                  size='small'
                >
                  <MenuItem value=''>Select product</MenuItem>
                  {products.map((product) => (
                    <MenuItem key={product.id} value={String(product.id)}>
                      {product.name}
                    </MenuItem>
                  ))}
                </TextField>
              </Grid>

              <Grid size={{ xs: 12, md: 2 }}>
                <TextField
                  label='Quantity'
                  type='number'
                  value={itemQuantity}
                  onChange={(event) => setItemQuantity(event.target.value)}
                  fullWidth
                  size='small'
                />
              </Grid>

              <Grid size={{ xs: 12, md: 2 }}>
                <TextField
                  label='Unit Price'
                  type='number'
                  value={itemUnitPrice}
                  onChange={(event) => setItemUnitPrice(event.target.value)}
                  fullWidth
                  size='small'
                />
              </Grid>

              <Grid size={{ xs: 12, md: 1 }}>
                <Button
                  variant='outlined'
                  fullWidth
                  onClick={handleAddItem}
                  sx={{ height: '100%' }}
                >
                  Add
                </Button>
              </Grid>
            </Grid>

            <TableContainer sx={{ mb: 2 }}>
              <Table size='small'>
                <TableHead>
                  <TableRow>
                    <SortableHeader {...draft.headers} column='product' sx={{ fontWeight: 700 }}>Product</SortableHeader>
                    <SortableHeader {...draft.headers} column='quantity' sx={{ fontWeight: 700 }} align='right'>
                      Qty
                    </SortableHeader>
                    <SortableHeader {...draft.headers} column='price' sx={{ fontWeight: 700 }} align='right'>
                      Unit Price
                    </SortableHeader>
                    <SortableHeader {...draft.headers} column='total' sx={{ fontWeight: 700 }} align='right'>
                      Line Total
                    </SortableHeader>
                    <TableCell sx={{ fontWeight: 700 }} align='center'>
                      Action
                    </TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {saleItems.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={5} sx={{ color: '#888888' }}>
                        No items added.
                      </TableCell>
                    </TableRow>
                  ) : (
                    draft.rows.map((item) => (
                      <TableRow key={item.index} hover>
                        <TableCell>
                          {productById.get(item.product_id)?.name ??
                            `Product #${item.product_id}`}
                        </TableCell>
                        <TableCell align='right'>{item.quantity}</TableCell>
                        <TableCell align='right'>{item.unit_price}</TableCell>
                        <TableCell align='right'>
                          {(item.quantity * item.unit_price).toFixed(2)}
                        </TableCell>
                        <TableCell align='center'>
                          <IconButton
                            size='small'
                            onClick={() => handleRemoveItem(item.index)}
                          >
                            <DeleteOutlineIcon fontSize='small' />
                          </IconButton>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </TableContainer>

            <Stack direction='row' justifyContent='flex-end'>
              <Button
                variant='contained'
                disabled={creatingSale}
                onClick={() => void handleCreateSale()}
              >
                {creatingSale ? 'Submitting...' : 'Create Sale'}
              </Button>
            </Stack>
          </Paper>
        </Grid>

        <Grid size={{ xs: 12, lg: 5 }}>
          <Paper elevation={0} sx={{ p: 3, borderRadius: 3 }}>
            <Typography variant='h6' sx={{ fontWeight: 700, mb: 2 }}>
              Sale Detail Lookup
            </Typography>

            <Stack direction='row' spacing={1.5} sx={{ mb: 2 }}>
              <TextField
                label='Order ID'
                type='number'
                value={lookupOrderId}
                onChange={(event) => setLookupOrderId(event.target.value)}
                fullWidth
                size='small'
              />
              <Button
                variant='outlined'
                onClick={() => void handleLookupSale()}
                disabled={lookupLoading}
              >
                {lookupLoading ? 'Checking...' : 'Lookup'}
              </Button>
            </Stack>

            {lookupDetail && (
              <Paper
                ref={lookupResult}
                elevation={0}
                sx={{ p: 2, borderRadius: 2, backgroundColor: '#fafafa' }}
              >
                <Typography variant='body2' sx={{ color: '#666666' }}>
                  Order ID
                </Typography>
                <Typography variant='body1' sx={{ fontWeight: 600, mb: 1 }}>
                  {lookupDetail.id}
                </Typography>

                <Typography variant='body2' sx={{ color: '#666666' }}>
                  Order Date
                </Typography>
                <Typography variant='body1' sx={{ fontWeight: 600, mb: 1 }}>
                  {new Date(lookupDetail.order_date).toLocaleString()}
                </Typography>

                <Typography variant='body2' sx={{ color: '#666666' }}>
                  Sales Channel
                </Typography>
                <Typography variant='body1' sx={{ fontWeight: 600, mb: 1 }}>
                  {lookupDetail.sales_channel}
                </Typography>

                <Typography variant='body2' sx={{ color: '#666666' }}>
                  Total Amount
                </Typography>
                <Typography variant='body1' sx={{ fontWeight: 700 }}>
                  {lookupDetail.total_amount}
                </Typography>

                <Typography
                  variant='subtitle2'
                  sx={{ mt: 2, mb: 1, fontWeight: 700 }}
                >
                  Order Items
                </Typography>

                <TableContainer>
                  <Table size='small'>
                    <TableHead>
                      <TableRow>
                        <SortableHeader {...orderLines.headers} column='product'>Product</SortableHeader>
                        <SortableHeader {...orderLines.headers} column='quantity' align='right'>Qty</SortableHeader>
                        <SortableHeader {...orderLines.headers} column='price' align='right'>Unit Price</SortableHeader>
                        <SortableHeader {...orderLines.headers} column='total' align='right'>Line Total</SortableHeader>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {orderLines.rows.map((item, index) => (
                        <TableRow key={`${item.product_id}-${index}`}>
                          <TableCell>
                            {productById.get(item.product_id)?.name ??
                              `Product #${item.product_id}`}
                          </TableCell>
                          <TableCell align='right'>{item.quantity}</TableCell>
                          <TableCell align='right'>{item.unit_price}</TableCell>
                          <TableCell align='right'>{item.line_total}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </TableContainer>
              </Paper>
            )}
          </Paper>
        </Grid>

        <Grid size={{ xs: 12 }}>
          <Paper elevation={0} sx={{ p: 3, borderRadius: 3 }}>
            <Typography variant='h6' sx={{ fontWeight: 700, mb: 2 }}>
              Sales List
            </Typography>

            <Grid container spacing={1.5} sx={{ mb: 2 }}>
              <Grid size={{ xs: 12, md: 2 }}>
                <TextField
                  label='Date From'
                  type='date'
                  value={filterDateFrom}
                  onChange={(event) => setFilterDateFrom(event.target.value)}
                  InputLabelProps={{ shrink: true }}
                  fullWidth
                  size='small'
                />
              </Grid>

              <Grid size={{ xs: 12, md: 2 }}>
                <TextField
                  label='Date To'
                  type='date'
                  value={filterDateTo}
                  onChange={(event) => setFilterDateTo(event.target.value)}
                  InputLabelProps={{ shrink: true }}
                  fullWidth
                  size='small'
                />
              </Grid>

              <Grid size={{ xs: 12, md: 2 }}>
                <TextField
                  label='Sales Channel'
                  value={filterChannel}
                  onChange={(event) => setFilterChannel(event.target.value)}
                  fullWidth
                  size='small'
                />
              </Grid>

              <Grid size={{ xs: 12, md: 2 }}>
                <TextField
                  select
                  label='Product'
                  value={filterProductId}
                  onChange={(event) => setFilterProductId(event.target.value)}
                  fullWidth
                  size='small'
                >
                  <MenuItem value=''>All products</MenuItem>
                  {products.map((product) => (
                    <MenuItem key={product.id} value={String(product.id)}>
                      {product.name}
                    </MenuItem>
                  ))}
                </TextField>
              </Grid>

              <Grid size={{ xs: 12, md: 2 }}>
                <Stack direction='row' spacing={1}>
                  <Button
                    variant='contained'
                    fullWidth
                    onClick={handleApplyFilters}
                  >
                    Apply
                  </Button>
                  <Button
                    variant='outlined'
                    fullWidth
                    onClick={handleResetFilters}
                  >
                    Reset
                  </Button>
                </Stack>
              </Grid>
            </Grid>

            {salesError && <Alert severity='error' sx={{ mb: 2 }} action={
              <Button color='inherit' size='small' onClick={() => setSalesRevision((revision) => revision + 1)}>Retry</Button>
            }>{salesError}</Alert>}
            {loadingSales ? (
              <Stack direction='row' justifyContent='center' sx={{ py: 4 }}>
                <CircularProgress size={24} />
              </Stack>
            ) : (
              <TableContainer>
                <Table size='small'>
                  <TableHead>
                    <TableRow>
                      <SortableHeader {...sortHeaders} column='id' sx={{ fontWeight: 700 }}>Order ID</SortableHeader>
                      <SortableHeader {...sortHeaders} column='date' sx={{ fontWeight: 700 }}>Order Date</SortableHeader>
                      <SortableHeader {...sortHeaders} column='channel' sx={{ fontWeight: 700 }}>Channel</SortableHeader>
                      <SortableHeader {...sortHeaders} column='amount' sx={{ fontWeight: 700 }} align='right'>
                        Total Amount
                      </SortableHeader>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {salesPage.items.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={4} sx={{ color: '#888888' }}>
                          No sales found.
                        </TableCell>
                      </TableRow>
                    ) : (
                      salesPage.items.map((sale) => (
                        <TableRow key={sale.id} hover>
                          <TableCell>{sale.id}</TableCell>
                          <TableCell>
                            {new Date(sale.order_date).toLocaleString()}
                          </TableCell>
                          <TableCell>{sale.sales_channel}</TableCell>
                          <TableCell align='right'>
                            {sale.total_amount}
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </TableContainer>
            )}
            <TablePagination component='div' count={salesPage.total}
              page={Math.min(page, Math.max(0, Math.ceil(salesPage.total / rowsPerPage) - 1))}
              rowsPerPage={rowsPerPage} rowsPerPageOptions={[10, 25, 50, 100]}
              labelRowsPerPage='Orders per page' disabled={loadingSales}
              onPageChange={(_, nextPage) => setPage(nextPage)}
              onRowsPerPageChange={(event) => { setRowsPerPage(Number(event.target.value)); setPage(0) }}
              sx={{ '& .MuiTablePagination-toolbar': { px: 0, flexWrap: 'wrap' } }} />
          </Paper>
        </Grid>
      </Grid>
    </Box>
  )
}

export default Sales
