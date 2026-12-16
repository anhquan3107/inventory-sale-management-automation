import { useEffect, useState } from 'react'
import {
  Alert, Autocomplete, Box, Button, Chip, CircularProgress, IconButton, MenuItem,
  Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow,
  TextField, Tooltip, Typography,
} from '@mui/material'
import Refresh from '@mui/icons-material/Refresh'
import { apiErrorMessage } from '../../api/errors'
import { inventoryLogApi } from '../../api/inventory-log'
import { useTableSort } from '../../hooks/use-table-sort'
import type { InventoryLogResponse, InventoryLogType } from '../../types/inventory'
import type { ProductResponse } from '../../types/product'
import { formatQuantity, formatTimestamp } from '../../utils/format'
import SortableHeader from '../SortableHeader'

const movementLabels: Record<InventoryLogType, string> = {
  INIT: 'Opening stock',
  SALE: 'Sale',
  RESTOCK: 'Restock',
  ADJUSTMENT: 'Adjustment',
  RETURN: 'Return',
  M5_REPLAY: 'M5 simulated sale',
}

interface Props {
  products: ProductResponse[]
  productId: number | undefined
  onProductChange: (id?: number) => void
}

export default function MovementLog({ products, productId, onProductChange }: Props) {
  const [type, setType] = useState<InventoryLogType | ''>('')
  const [limit, setLimit] = useState(100)
  const [revision, setRevision] = useState(0)
  const [page, setPage] = useState(0)
  const [perPage, setPerPage] = useState(10)
  const [result, setResult] = useState<{ key: string; rows: InventoryLogResponse[]; error?: string }>()
  const key = JSON.stringify([productId, type, limit, revision])
  const ready = result?.key === key
  const error = ready && result.error
  const productsById = new Map(products.map((product) => [product.id, product]))
  const table = useTableSort(ready ? result.rows : [], {
    product: (row) => productsById.get(row.product_id)?.name ?? `Product #${row.product_id}`,
    change: (row) => row.change_quantity,
    type: (row) => movementLabels[row.log_type],
    date: (row) => Date.parse(row.log_date),
    before: (row) => row.quantity_before,
    after: (row) => row.quantity_after,
    reference: (row) => row.reference_id,
  }, {
    initialSort: { sort_by: 'date', sort_direction: 'desc' },
    onChange: () => setPage(0),
  })
  const currentPage = Math.min(page, Math.max(0, Math.ceil(table.rows.length / perPage) - 1))
  const selected = productId ? productsById.get(productId) ?? { id: productId, name: `Product #${productId}`, sku: '' } : null
  const productOptions = selected && !productsById.has(selected.id) ? [selected, ...products] : products

  useEffect(() => {
    const controller = new AbortController()
    inventoryLogApi.list({ product_id: productId, log_type: type || undefined, limit }, controller.signal)
      .then((rows) => { if (!controller.signal.aborted) setResult({ key, rows }) })
      .catch((reason) => {
        if (!controller.signal.aborted) setResult({ key, rows: [], error: apiErrorMessage(reason, 'Could not load inventory movements.') })
      })
    return () => controller.abort()
  }, [key, productId, type, limit])

  function refresh() {
    setPage(0)
    setRevision((value) => value + 1)
  }

  return (
    <>
      <Box sx={{
        p: { xs: 1.5, sm: 2 },
        display: 'grid',
        gridTemplateColumns: { xs: 'minmax(0, 1fr) minmax(0, 1fr) auto', sm: 'minmax(170px, 260px) minmax(125px, 180px) 124px auto' },
        alignItems: 'center', gap: 1.25,
      }}>
        <Autocomplete
          size='small'
          options={productOptions}
          value={selected}
          onChange={(_, product) => { onProductChange(product?.id); setPage(0) }}
          isOptionEqualToValue={(option, value) => option.id === value.id}
          getOptionKey={(option) => option.id}
          getOptionLabel={(option) => option.sku ? `${option.name} · ${option.sku}` : option.name}
          renderInput={(params) => <TextField {...params} label='Product' placeholder='All products' slotProps={{ inputLabel: { shrink: true } }} />}
          sx={{ minWidth: 0, gridColumn: { xs: '1 / -1', sm: 'auto' } }}
        />
        <TextField
          select size='small' label='Movement type' value={type}
          slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}
          onChange={(event) => { setType(event.target.value as InventoryLogType | ''); setPage(0) }}
        >
          <MenuItem value=''>All types</MenuItem>
          {Object.entries(movementLabels).map(([value, label]) => <MenuItem key={value} value={value}>{label}</MenuItem>)}
        </TextField>
        <TextField
          select size='small' label='Recent entries' value={limit}
          onChange={(event) => { setLimit(Number(event.target.value)); setPage(0) }}
        >
          {[100, 250, 500].map((count) => <MenuItem key={count} value={count}>Last {count}</MenuItem>)}
        </TextField>
        <Tooltip title='Refresh inventory log'>
          <IconButton aria-label='Refresh inventory log' onClick={refresh} sx={{ justifySelf: 'end' }}><Refresh /></IconButton>
        </Tooltip>
      </Box>
      {error && <Alert severity='error' sx={{ mx: 2, mb: 2 }} action={<Button onClick={refresh}>Retry</Button>}>{error}</Alert>}
      <TableContainer role='region' aria-label='Scrollable inventory log' tabIndex={0}>
        <Table size='small' aria-label='Inventory log' aria-busy={!ready} sx={{
          minWidth: 755,
          '& .MuiTableRow-hover > .MuiTableCell-root': { py: { xs: 0.875, sm: 1 } },
        }}>
          <TableHead><TableRow>
            <SortableHeader {...table.headers} column='product'>Product</SortableHeader>
            <SortableHeader {...table.headers} column='change' align='right'>Change</SortableHeader>
            <SortableHeader {...table.headers} column='type'>Movement</SortableHeader>
            <SortableHeader {...table.headers} column='date'>Date and time</SortableHeader>
            <SortableHeader {...table.headers} column='before' align='right'>Before</SortableHeader>
            <SortableHeader {...table.headers} column='after' align='right'>After</SortableHeader>
            <SortableHeader {...table.headers} column='reference' align='right'>Ref ID</SortableHeader>
          </TableRow></TableHead>
          <TableBody>
            {!ready ? (
              <TableRow><TableCell colSpan={7} align='center' sx={{ py: 4 }}><CircularProgress size={24} aria-label='Loading inventory log' /></TableCell></TableRow>
            ) : table.rows.length > 0 ? (
              table.rows.slice(currentPage * perPage, (currentPage + 1) * perPage).map((row) => (
                <TableRow key={row.id} hover>
                  <TableCell component='th' scope='row' sx={{ fontWeight: 600, minWidth: 155 }}>
                    {productsById.get(row.product_id)?.name ?? `Product #${row.product_id}`}
                    <Typography
                      component='span' variant='caption' color='text.secondary'
                      sx={{ display: { xs: 'block', md: 'none' }, lineHeight: 1.25, fontWeight: 400 }}
                    >
                      {formatTimestamp(row.log_date)}
                    </Typography>
                  </TableCell>
                  <TableCell align='right' sx={{
                    fontWeight: 700, fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap',
                    color: row.change_quantity > 0 ? 'success.dark' : row.change_quantity < 0 ? 'error.dark' : 'text.secondary',
                  }}>
                    {row.change_quantity > 0 && '+'}{formatQuantity(row.change_quantity)}
                  </TableCell>
                  <TableCell><Chip size='small' variant='outlined' label={movementLabels[row.log_type]} /></TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap', color: 'text.secondary' }}>{formatTimestamp(row.log_date)}</TableCell>
                  <TableCell align='right' sx={{ fontVariantNumeric: 'tabular-nums' }}>{formatQuantity(row.quantity_before)}</TableCell>
                  <TableCell align='right' sx={{ fontVariantNumeric: 'tabular-nums' }}>{formatQuantity(row.quantity_after)}</TableCell>
                  <TableCell align='right' sx={{ color: 'text.secondary' }}>{row.reference_id ?? '—'}</TableCell>
                </TableRow>
              ))
            ) : !error && (
              <TableRow><TableCell colSpan={7} sx={{ py: 4, color: 'text.secondary' }}>
                {productId || type ? 'No movements match these filters.' : 'No inventory movements yet.'}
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
    </>
  )
}
