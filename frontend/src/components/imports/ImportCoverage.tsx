import {
  Button, Checkbox, FormControlLabel, Grid, Paper, Stack, TextField, Typography,
} from '@mui/material'

export interface CoverageDraft {
  product_id: number
  sku: string
  observed_from: string
  observed_through: string
  product_tracked_from: string
  confirms_complete_sales: boolean
  confirms_product_tracked: boolean
  assumptions: string
}

export function ImportCoverage({ draft, disabled, latestDate, onChange, onRemove }: {
  draft: CoverageDraft
  disabled: boolean
  latestDate: string
  onChange: (draft: CoverageDraft) => void
  onRemove: () => void
}) {
  const dates = [
    ['product_tracked_from', 'Product tracked from'],
    ['observed_from', 'Coverage starts'],
    ['observed_through', 'Coverage ends'],
  ] as const

  return (
    <Paper variant='outlined' sx={{ p: 2 }}>
      <Stack spacing={1.5}>
        <Stack direction='row' alignItems='center' justifyContent='space-between'>
          <Typography variant='subtitle2'>{draft.sku} (#{draft.product_id})</Typography>
          <Button size='small' disabled={disabled} onClick={onRemove}>Remove</Button>
        </Stack>
        <Grid container spacing={1.5}>
          {dates.map(([field, label]) => (
            <Grid key={field} size={{ xs: 12, md: 4 }}>
              <TextField size='small' label={label} type='date' value={draft[field]} fullWidth required
                disabled={disabled}
                slotProps={{ inputLabel: { shrink: true }, htmlInput: { max: latestDate } }}
                onChange={(event) => onChange({ ...draft, [field]: event.target.value })} />
            </Grid>
          ))}
        </Grid>
        <TextField label='Assumptions' size='small' value={draft.assumptions} multiline required
          disabled={disabled} slotProps={{ htmlInput: { maxLength: 500 } }}
          onChange={(event) => onChange({ ...draft, assumptions: event.target.value })} />
        <FormControlLabel label='Sales records are complete, including days with zero sales.'
          control={<Checkbox checked={draft.confirms_complete_sales} disabled={disabled} onChange={(_, checked) =>
            onChange({ ...draft, confirms_complete_sales: checked })} />} />
        <FormControlLabel label='The product was tracked and available throughout the window.'
          control={<Checkbox checked={draft.confirms_product_tracked} disabled={disabled} onChange={(_, checked) =>
            onChange({ ...draft, confirms_product_tracked: checked })} />} />
      </Stack>
    </Paper>
  )
}
