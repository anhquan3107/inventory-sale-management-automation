import { useState, type FormEvent } from 'react'
import { Alert, Button, Grid, InputAdornment, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material'
import { decisionApi } from '../../api/decision'
import { apiErrorMessage } from '../../api/errors'
import type { PolicyValues, ReplenishmentPolicy, ServiceLevel } from '../../types/replenishment'
import { integerInRange, weekLabel } from '../../utils/format'

const defaults: PolicyValues = {
  lead_time_weeks: 1,
  review_interval_weeks: 1,
  safety_stock: 0,
  minimum_order_quantity: 0,
  pack_size: 1,
}

const fields = [
  { key: 'lead_time_weeks', label: 'Lead time', min: 1, max: 25, unit: 'weeks' },
  { key: 'review_interval_weeks', label: 'Review interval', min: 1, max: 25, unit: 'weeks' },
  { key: 'safety_stock', label: 'Safety stock', min: 0, unit: 'units' },
  { key: 'minimum_order_quantity', label: 'Minimum order', min: 0, unit: 'units' },
  { key: 'pack_size', label: 'Pack size', min: 1, unit: 'units' },
] as const

type Draft = Record<keyof PolicyValues, string>

function draftFor(policy?: ReplenishmentPolicy): Draft {
  const values = policy ?? defaults
  return {
    lead_time_weeks: String(values.lead_time_weeks),
    review_interval_weeks: String(values.review_interval_weeks),
    safety_stock: String(values.safety_stock),
    service_level: values.service_level?.toString() ?? '',
    minimum_order_quantity: String(values.minimum_order_quantity),
    pack_size: String(values.pack_size),
  }
}

interface Props {
  productId: number
  policy?: ReplenishmentPolicy
  onSave: (policy: ReplenishmentPolicy) => void
  onDirtyChange: (dirty: boolean) => void
}

export default function PolicyForm({ productId, policy, onSave, onDirtyChange }: Props) {
  const [draft, setDraft] = useState(() => draftFor(policy))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const original = draftFor(policy)
  const changed = (values: Draft) => values.service_level !== original.service_level
    || fields.some(({ key }) => values[key] !== original[key])
  const dirty = changed(draft)
  const activeFields = fields.filter(({ key }) => key !== 'safety_stock' || !draft.service_level)
  const protectionWeeks = Number(draft.lead_time_weeks) + Number(draft.review_interval_weeks)
  const validWeeks = integerInRange(draft.lead_time_weeks, 1, 25)
    && integerInRange(draft.review_interval_weeks, 1, 25)

  function change(key: keyof PolicyValues, value: string) {
    const next = { ...draft, [key]: value }
    setDraft(next)
    setSaved(false)
    setError('')
    onDirtyChange(changed(next))
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || (policy && !dirty)) return
    const invalidField = activeFields.find(({ key, min, ...field }) => !integerInRange(
      draft[key], min, 'max' in field ? field.max : undefined,
    ))
    if (invalidField) {
      const range = 'max' in invalidField
        ? `between ${invalidField.min} and ${invalidField.max}`
        : `of at least ${invalidField.min}`
      setError(`${invalidField.label} requires a whole number ${range}.`)
      return
    }
    if (protectionWeeks > 26) {
      setError('Lead time and review interval must total 26 weeks or fewer.')
      return
    }

    setSaving(true)
    setError('')
    try {
      const result = await decisionApi.savePolicy(productId, {
        lead_time_weeks: Number(draft.lead_time_weeks),
        review_interval_weeks: Number(draft.review_interval_weeks),
        safety_stock: integerInRange(draft.safety_stock, 0) ? Number(draft.safety_stock) : (policy?.safety_stock ?? 0),
        service_level: draft.service_level ? Number(draft.service_level) as ServiceLevel : null,
        minimum_order_quantity: Number(draft.minimum_order_quantity),
        pack_size: Number(draft.pack_size),
      })
      onSave(result)
      setDraft(draftFor(result))
      onDirtyChange(false)
      setSaved(true)
    } catch (error) {
      setError(apiErrorMessage(error, 'Could not save the replenishment policy. Try again.'))
    } finally {
      setSaving(false)
    }
  }

  function reset() {
    setDraft(original)
    setError('')
    onDirtyChange(false)
  }

  return (
    <Stack component='form' onSubmit={save} spacing={1.5}>
      <Grid container spacing={1.5}>
        <Grid size={{ xs: 12, sm: 6 }}>
          <TextField select label='Safety stock method' size='small' fullWidth disabled={saving}
            value={draft.service_level} onChange={(event) => change('service_level', event.target.value)}
            slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}>
            <MenuItem value=''>Fixed units</MenuItem>
            {[90, 95, 99].map((level) => <MenuItem key={level} value={String(level)}>{level}% service level</MenuItem>)}
          </TextField>
        </Grid>
        {activeFields.map(({ key, label, unit }) => (
          <Grid key={key} size={{ xs: 12, sm: 6 }}>
            <TextField
              label={label}
              size='small'
              fullWidth
              required
              disabled={saving}
              value={draft[key]}
              onChange={(event) => change(key, event.target.value)}
              slotProps={{
                htmlInput: { inputMode: 'numeric' },
                input: { endAdornment: <InputAdornment position='end'>{unit}</InputAdornment> },
              }}
            />
          </Grid>
        ))}
      </Grid>

      {draft.service_level && <Typography variant='body2' color='text.secondary'>
        Estimates the stock buffer from the selected forecast’s weekly test RMSE and the protection period.
      </Typography>}

      <Paper elevation={0} sx={{ p: 2, borderRadius: 2, bgcolor: '#fafafa' }}>
        <Typography variant='body2' color='text.secondary'>Protection period</Typography>
        <Typography variant='body1' sx={{ fontWeight: 600 }}>
          {validWeeks ? weekLabel(protectionWeeks) : '—'}
        </Typography>
        <Typography variant='body2' color='text.secondary'>Lead time + review interval</Typography>
      </Paper>

      {error && <Alert severity='error'>{error}</Alert>}
      {saved && <Alert severity='success'>Policy saved as version {policy?.version}.</Alert>}

      <Stack direction='row' spacing={1} justifyContent='flex-end'>
        {dirty && <Button onClick={reset} disabled={saving}>Reset edits</Button>}
        <Button type='submit' variant='contained' loading={saving} disabled={!!policy && !dirty}>
          Save policy
        </Button>
      </Stack>
    </Stack>
  )
}
