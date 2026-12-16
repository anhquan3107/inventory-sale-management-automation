import { useState, type FormEvent } from 'react'
import {
  Alert, Autocomplete, Button, Dialog, DialogActions, DialogContent, DialogTitle,
  Stack, TextField, Typography,
} from '@mui/material'
import { apiErrorMessage } from '../../api/errors'
import { inventoryApi } from '../../api/inventory'
import type { InventoryResponse } from '../../types/inventory'
import type { ProductResponse } from '../../types/product'
import { formatQuantity } from '../../utils/format'

interface Props {
  balance?: InventoryResponse
  productName?: string
  availableProducts: ProductResponse[]
  onClose: () => void
  onSaved: (balance: InventoryResponse) => void
}

export default function StockDialog({ balance, productName, availableProducts, onClose, onSaved }: Props) {
  const [product, setProduct] = useState<ProductResponse | null>(null)
  const [quantity, setQuantity] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const productId = balance?.product_id ?? product?.id
  const value = Number(quantity)
  const whole = /^-?\d+$/.test(quantity.trim()) && Number.isSafeInteger(value)
  const current = balance?.quantity_on_hand ?? 0
  const projected = current + value
  const title = balance ? 'Adjust stock' : 'Set opening stock'

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || productId === undefined) return
    if (!whole || (balance ? value === 0 || projected < 0 : value < 0)) {
      setError(balance
        ? 'Enter a nonzero whole-unit change that keeps the balance at zero or above.'
        : 'Enter a whole number of units, zero or above.')
      return
    }
    setError('')
    setBusy(true)
    try {
      const updated = balance
        ? await inventoryApi.adjust({ product_id: productId, change_quantity: value })
        : await inventoryApi.init({ product_id: productId, quantity: value })
      onSaved(updated)
    } catch (reason) {
      setError(apiErrorMessage(reason, 'Could not save the stock change.'))
      setBusy(false)
    }
  }

  const canEdit = Boolean(balance || availableProducts.length)

  return (
    <Dialog open fullWidth maxWidth='xs' onClose={busy ? undefined : onClose} aria-labelledby='stock-dialog-title'>
      <DialogTitle id='stock-dialog-title'>{title}</DialogTitle>
      <DialogContent dividers>
        {canEdit ? (
          <Stack component='form' id='stock-change-form' onSubmit={save} spacing={2}>
            {balance ? (
              <Stack spacing={0.25}>
                <Typography fontWeight={700}>{productName}</Typography>
                <Typography variant='body2' color='text.secondary'>On hand · {formatQuantity(current)} units</Typography>
              </Stack>
            ) : (
              <Autocomplete
                options={availableProducts}
                value={product}
                onChange={(_, next) => setProduct(next)}
                getOptionLabel={(option) => `${option.name} · ${option.sku}`}
                getOptionKey={(option) => option.id}
                disabled={busy}
                renderInput={(params) => <TextField {...params} label='Product' autoFocus />}
              />
            )}
            <TextField
              label={balance ? 'Change in units' : 'Opening quantity'}
              type='number'
              autoFocus={Boolean(balance)}
              required
              disabled={busy}
              value={quantity}
              onChange={(event) => setQuantity(event.target.value)}
              slotProps={{ htmlInput: { step: 1, min: balance ? -current : 0 } }}
              helperText={balance ? 'Enter a positive number to add stock or a negative number to remove it.' : undefined}
            />
            {balance && whole && projected >= 0 && (
              <Typography variant='body2'>After adjustment · <strong>{formatQuantity(projected)} units</strong></Typography>
            )}
            {error && <Alert severity='error'>{error}</Alert>}
          </Stack>
        ) : <Typography color='text.secondary'>There are no products without an opening balance.</Typography>}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>{canEdit ? 'Cancel' : 'Close'}</Button>
        {canEdit && (
          <Button variant='contained' type='submit' form='stock-change-form' loading={busy} disabled={productId === undefined}>
            {balance ? 'Save adjustment' : 'Save opening stock'}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  )
}
