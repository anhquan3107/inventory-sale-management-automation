import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Alert, Box, Button, CircularProgress, IconButton, InputAdornment, Paper, Stack, Tab, Tabs,
  Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow,
  TextField, Tooltip, Typography,
} from '@mui/material'
import Add from '@mui/icons-material/Add'
import Close from '@mui/icons-material/Close'
import EditOutlined from '@mui/icons-material/EditOutlined'
import History from '@mui/icons-material/History'
import Refresh from '@mui/icons-material/Refresh'
import Search from '@mui/icons-material/Search'
import { apiErrorMessage } from '../api/errors'
import { inventoryApi } from '../api/inventory'
import { productsApi } from '../api/products'
import MovementLog from '../components/inventory/MovementLog'
import StockDialog from '../components/inventory/StockDialog'
import SortableHeader from '../components/SortableHeader'
import { useTableSort } from '../hooks/use-table-sort'
import type { InventoryResponse } from '../types/inventory'
import type { ProductResponse } from '../types/product'
import { formatQuantity } from '../utils/format'

interface StockResult {
  revision: number
  products: ProductResponse[]
  balances: InventoryResponse[]
  error?: string
}

export default function Inventory() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'log' ? 'log' : 'stock'
  const requestedProduct = Number(params.get('product'))
  const movementProduct = Number.isSafeInteger(requestedProduct) && requestedProduct > 0 ? requestedProduct : undefined
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<StockResult>()
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [perPage, setPerPage] = useState(10)
  const [dialog, setDialog] = useState<'opening' | InventoryResponse>()
  const [notice, setNotice] = useState('')
  const ready = result?.revision === revision
  const products = result?.products ?? []
  const balances = ready ? result.balances : []
  const productsById = new Map(products.map((product) => [product.id, product]))
  const findName = (id: number) => productsById.get(id)?.name ?? `Product #${id}`
  const query = search.trim().toLowerCase()
  const matches = balances.filter(({ product_id }) =>
    [findName(product_id), productsById.get(product_id)?.sku, String(product_id)]
      .some((value) => value?.toLowerCase().includes(query)),
  )
  const table = useTableSort(matches, {
    product: (item) => findName(item.product_id),
    sku: (item) => productsById.get(item.product_id)?.sku,
    quantity: (item) => item.quantity_on_hand,
  }, {
    initialSort: { sort_by: 'product', sort_direction: 'asc' },
    onChange: () => setPage(0),
  })
  const currentPage = Math.min(page, Math.max(0, Math.ceil(table.rows.length / perPage) - 1))

  useEffect(() => {
    let active = true
    Promise.all([productsApi.list(), inventoryApi.list()])
      .then(([products, balances]) => { if (active) setResult({ revision, products, balances }) })
      .catch((reason) => {
        if (active) setResult({ revision, products: [], balances: [], error: apiErrorMessage(reason, 'Could not load stock balances.') })
      })
    return () => { active = false }
  }, [revision])

  function openLog(productId?: number) {
    setParams(productId === undefined ? { tab: 'log' } : { tab: 'log', product: String(productId) })
  }

  function saveBalance(updated: InventoryResponse) {
    setResult((current) => {
      if (!current) return current
      const balances = current.balances.filter((item) => item.product_id !== updated.product_id)
      return { ...current, balances: [...balances, updated] }
    })
    setNotice(`${findName(updated.product_id)} now has ${formatQuantity(updated.quantity_on_hand)} units on hand.`)
    if (dialog === 'opening') {
      setSearch('')
      setPage(0)
    }
    setDialog(undefined)
  }

  const balanceIds = dialog === 'opening' ? new Set(balances.map((item) => item.product_id)) : undefined
  const selectedBalance = typeof dialog === 'object' ? dialog : undefined

  return (
    <Box>
      <Stack direction='row' spacing={1} justifyContent='space-between' alignItems='center' sx={{ minHeight: 40, mb: 2 }}>
        <Typography component='h1' variant='h5'>Inventory</Typography>
        {tab === 'stock' && (
          <Button variant='contained' startIcon={<Add />} disabled={!ready || Boolean(result.error)} onClick={() => setDialog('opening')}>
            Set opening stock
          </Button>
        )}
      </Stack>
      {notice && <Alert severity='success' sx={{ mb: 2 }} onClose={() => setNotice('')}>{notice}</Alert>}
      <Paper sx={{ borderRadius: 2.5, overflow: 'hidden' }}>
        <Tabs
          value={tab} aria-label='Inventory views' onChange={(_, value) => value === 'log' ? openLog() : setParams({})}
          sx={{ px: { xs: 0.5, sm: 1.5 }, borderBottom: 1, borderColor: 'divider' }}
        >
          <Tab label='Stock' value='stock' id='inventory-stock-tab' aria-controls='inventory-stock-panel' />
          <Tab label='Inventory log' value='log' id='inventory-log-tab' aria-controls='inventory-log-panel' />
        </Tabs>
        <Box role='tabpanel' id='inventory-stock-panel' aria-labelledby='inventory-stock-tab' hidden={tab !== 'stock'}>
          <Stack direction='row' alignItems='center' justifyContent='space-between' spacing={1} sx={{ p: { xs: 1.5, sm: 2 } }}>
            <TextField
              size='small' label='Search stock' placeholder='Product name or SKU' value={search}
              onChange={(event) => { setSearch(event.target.value); setPage(0) }}
              sx={{ width: { xs: '100%', sm: 340 } }}
              slotProps={{ input: {
                startAdornment: <InputAdornment position='start'><Search fontSize='small' /></InputAdornment>,
                endAdornment: search && <InputAdornment position='end'>
                  <IconButton size='small' aria-label='Clear stock search' onClick={() => { setSearch(''); setPage(0) }}><Close fontSize='small' /></IconButton>
                </InputAdornment>,
              } }}
            />
            <Tooltip title='Refresh stock'>
              <IconButton aria-label='Refresh stock' onClick={() => setRevision((value) => value + 1)}><Refresh /></IconButton>
            </Tooltip>
          </Stack>
          {ready && result.error && <Alert severity='error' sx={{ mx: 2, mb: 2 }}
            action={<Button onClick={() => setRevision((value) => value + 1)}>Retry</Button>}>{result.error}</Alert>}
          <TableContainer>
            <Table size='small' aria-label='Current stock' aria-busy={!ready} sx={{
              '& .MuiTableCell-root': { px: { xs: 1, sm: 2 } },
              '& .MuiTableRow-hover > .MuiTableCell-root': { py: { xs: 0.875, sm: 1 } },
            }}>
              <TableHead><TableRow>
                <SortableHeader {...table.headers} column='product'>Product</SortableHeader>
                <SortableHeader {...table.headers} column='sku'>SKU</SortableHeader>
                <SortableHeader {...table.headers} column='quantity' align='right'>On hand</SortableHeader>
                <TableCell scope='col' align='right'>Actions</TableCell>
              </TableRow></TableHead>
              <TableBody>
                {!ready ? (
                  <TableRow><TableCell colSpan={4} align='center' sx={{ py: 4 }}><CircularProgress size={24} aria-label='Loading stock balances' /></TableCell></TableRow>
                ) : table.rows.length ? (
                  table.rows.slice(currentPage * perPage, (currentPage + 1) * perPage).map((item) => {
                    const name = findName(item.product_id)
                    return (
                      <TableRow key={item.product_id} hover>
                        <TableCell component='th' scope='row' sx={{ fontWeight: 600, overflowWrap: 'anywhere' }}>{name}</TableCell>
                        <TableCell sx={{ color: 'text.secondary', overflowWrap: 'anywhere' }}>{productsById.get(item.product_id)?.sku ?? '—'}</TableCell>
                        <TableCell align='right' sx={{ fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>
                          {formatQuantity(item.quantity_on_hand)}
                        </TableCell>
                        <TableCell align='right'>
                          <Stack direction='row' justifyContent='flex-end'>
                            <Tooltip title='Adjust stock'>
                              <IconButton size='small' aria-label={`Adjust stock for ${name}`} onClick={() => setDialog(item)}>
                                <EditOutlined fontSize='small' />
                              </IconButton>
                            </Tooltip>
                            <Tooltip title='View inventory log'>
                              <IconButton size='small' aria-label={`View inventory log for ${name}`} onClick={() => openLog(item.product_id)}>
                                <History fontSize='small' />
                              </IconButton>
                            </Tooltip>
                          </Stack>
                        </TableCell>
                      </TableRow>
                    )
                  })
                ) : !result.error && (
                  <TableRow><TableCell colSpan={4} align='center' sx={{ py: 4, color: 'text.secondary' }}>
                    {search.trim() ? 'No stock balances match your search.' : 'No stock balances yet. Set opening stock to get started.'}
                  </TableCell></TableRow>
                )}
              </TableBody>
            </Table>
          </TableContainer>
          <TablePagination
            component='div' count={table.rows.length} page={currentPage} rowsPerPage={perPage}
            rowsPerPageOptions={[10, 25, 50]} labelRowsPerPage='Rows'
            onPageChange={(_, nextPage) => setPage(nextPage)}
            onRowsPerPageChange={(event) => { setPerPage(Number(event.target.value)); setPage(0) }}
            sx={{ '& .MuiTablePagination-toolbar': { px: { xs: 1, sm: 2 } } }}
          />
        </Box>
        <Box role='tabpanel' id='inventory-log-panel' aria-labelledby='inventory-log-tab' hidden={tab !== 'log'}>
          {tab === 'log' && <MovementLog
            products={products} productId={movementProduct} onProductChange={openLog}
          />}
        </Box>
      </Paper>
      {dialog && (
        <StockDialog
          balance={selectedBalance}
          productName={selectedBalance && findName(selectedBalance.product_id)}
          availableProducts={balanceIds ? products.filter((product) => !balanceIds.has(product.id)) : []}
          onClose={() => setDialog(undefined)}
          onSaved={saveBalance}
        />
      )}
    </Box>
  )
}
