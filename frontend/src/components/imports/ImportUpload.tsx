import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Alert, Button, Grid, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material'
import { importError, importsApi } from '../../api/imports'
import type { ImportBatch } from '../../types/imports'
import { importPanel } from './importPanel'

const fields = [
  ['invoice_no', 'Invoice number'], ['sku', 'SKU'], ['quantity', 'Quantity'],
  ['unit_price', 'Unit price'], ['order_date', 'Order timestamp'],
  ['sales_channel', 'Sales channel'], ['source_line_id', 'Source line ID (optional)'],
] as const
const template = [
  fields.map(([field]) => field).join(','),
  'EXAMPLE-001,REPLACE-WITH-ACTIVE-SKU,2,12.50,2024-01-01T10:00:00Z,ONLINE,',
].join('\r\n')

interface Props {
  disabled: boolean
  onBusy: (busy: boolean) => void
  onPreview: (batch: ImportBatch) => void
  onDraftChange: () => void
}

export function ImportUpload({ disabled, onBusy, onPreview, onDraftChange }: Props) {
  const [sources, setSources] = useState<string[] | null>(null)
  const [source, setSource] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [headers, setHeaders] = useState<string[]>([])
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const [sourceError, setSourceError] = useState('')
  const [sourceRefresh, setSourceRefresh] = useState(0)
  const submitting = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    importsApi.sources(controller.signal).then((options) => {
      if (controller.signal.aborted) return
      setSources(options)
      setSource((current) => options.includes(current) ? current : options.length === 1 ? options[0] : '')
      setSourceError('')
    }).catch((err) => {
      if (!controller.signal.aborted) setSourceError(importError(err).message)
    })
    return () => controller.abort()
  }, [sourceRefresh])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!file || !source || disabled || submitting.current) return
    if (file.size > 10 * 1024 * 1024) {
      setError('Choose a CSV file of at most 10 MiB.')
      return
    }
    setError('')
    submitting.current = true
    onBusy(true)
    try {
      const batch = await importsApi.preview(file, source, mapping)
      setHeaders([...new Set(batch.report.headers)].filter((header) => header.trim()))
      onPreview(batch)
    } catch (err) {
      setError(importError(err).message)
    } finally {
      submitting.current = false
      onBusy(false)
    }
  }

  return (
    <Paper elevation={0} sx={importPanel}>
      <Stack component='form' id='import-upload' spacing={2} onSubmit={submit}>
        <Typography variant='h6' sx={{ fontWeight: 700 }}>Upload CSV</Typography>
        <Typography variant='body2' color='text.secondary'>
          Use a UTF-8 CSV with complete invoices and active SKUs. Limit 10 MiB and 50,000 rows.
        </Typography>
        {sourceError && <Alert severity='error' action={
          <Button color='inherit' size='small' onClick={() => setSourceRefresh((value) => value + 1)}>Retry</Button>
        }>{sourceError}</Alert>}
        {sources?.length === 0 && <Alert severity='warning'>No import sources are configured.</Alert>}
        {error && <Alert severity='error'>{error}</Alert>}
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, md: 5 }}>
            <TextField select fullWidth size='small' label='Import source' value={source}
              disabled={disabled || !sources?.length}
              onChange={(event) => { setSource(event.target.value); onDraftChange() }}>
              <MenuItem value='' disabled>Select a source</MenuItem>
              {sources?.map((option) => <MenuItem key={option} value={option}>{option}</MenuItem>)}
            </TextField>
          </Grid>
          <Grid size={{ xs: 12, md: 7 }}>
            <TextField fullWidth size='small' type='file' label='Sales CSV'
              disabled={disabled}
              slotProps={{ inputLabel: { shrink: true }, htmlInput: { accept: '.csv,text/csv' } }}
              onChange={(event) => {
                setFile((event.target as HTMLInputElement).files?.[0] ?? null)
                setHeaders([])
                setMapping({})
                setError('')
                onDraftChange()
              }} />
          </Grid>
        </Grid>
        {headers.length > 0 && <>
          <Typography variant='subtitle1' sx={{ fontWeight: 600 }}>Column mapping</Typography>
          <Typography variant='body2' color='text.secondary'>
            Match each required field to a CSV header, then preview again after any changes.
          </Typography>
          <Grid container spacing={2}>
            {fields.map(([field, label]) => (
              <Grid key={field} size={{ xs: 12, sm: 6, lg: 4 }}>
                <TextField select fullWidth size='small' label={label} disabled={disabled}
                  value={mapping[field] ?? (headers.includes(field) ? field : '')}
                  onChange={(event) => {
                    setMapping((current) => ({ ...current, [field]: event.target.value }))
                    onDraftChange()
                  }}>
                  <MenuItem value='' disabled={headers.includes(field) || Boolean(mapping[field])}>Unmapped</MenuItem>
                  {headers.map((header) => <MenuItem key={header} value={header}>{header}</MenuItem>)}
                </TextField>
              </Grid>
            ))}
          </Grid>
        </>}
        <Stack direction='row' useFlexGap flexWrap='wrap' spacing={1}>
          <Button type='submit' variant='contained' disabled={disabled || !file || !source}>
            {headers.length ? 'Preview CSV again' : 'Preview CSV'}
          </Button>
          <Button component='a' download='historical-sales-template.csv'
            href={`data:text/csv;charset=utf-8,${encodeURIComponent(template)}`}>Download CSV template</Button>
        </Stack>
      </Stack>
    </Paper>
  )
}
