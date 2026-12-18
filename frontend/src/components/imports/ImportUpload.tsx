import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Alert, Box, Button, Grid, IconButton, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material'
import { CheckCircleOutline, Close, FileUploadOutlined, InsertDriveFileOutlined } from '@mui/icons-material'
import { importError, importsApi } from '../../api/imports'
import type { ImportBatch } from '../../types/imports'
import { importPanel } from './importPanel'
import { m5Selection } from '../../utils/m5-import'

const fields = [
  ['invoice_no', 'Invoice number'], ['sku', 'SKU'], ['quantity', 'Quantity'],
  ['unit_price', 'Unit price'], ['order_date', 'Order timestamp'],
  ['sales_channel', 'Sales channel'], ['source_line_id', 'Source line ID (optional)'],
] as const
const template = [
  fields.map(([field]) => field).join(','),
  'EXAMPLE-001,REPLACE-WITH-ACTIVE-SKU,2,12.50,2024-01-01T10:00:00Z,ONLINE,',
].join('\r\n')

interface CsvPickerProps {
  label: string
  hint: string
  file: File | null
  disabled: boolean
  onChange: (file: File | null) => void
}

function CsvPicker({ label, hint, file, disabled, onChange }: CsvPickerProps) {
  const input = useRef<HTMLInputElement>(null)
  return (
    <Stack direction='row' alignItems='center' useFlexGap flexWrap='wrap' gap={1.5}
      sx={{ border: '1px solid', borderColor: file ? 'success.light' : 'divider',
        borderRadius: 1.5, p: 1.5, bgcolor: file ? '#f5fbf6' : '#fafafa' }}>
      <Box sx={{ display: 'grid', placeItems: 'center', width: 40, height: 40, borderRadius: 1,
        bgcolor: file ? '#e1f4e6' : 'grey.200' }}>
        {file ? <CheckCircleOutline color='success' /> : <InsertDriveFileOutlined color='action' />}
      </Box>
      <Box sx={{ flex: '1 1 180px', minWidth: 0 }}>
        <Typography variant='body2' fontWeight={600}>{label}</Typography>
        <Typography component='div' aria-live='polite' variant='body2' color='text.secondary'
          sx={{ overflowWrap: 'anywhere' }}>
          {file ? file.name : hint}
        </Typography>
      </Box>
      <input hidden type='file' ref={input} accept='.csv,text/csv' disabled={disabled}
        aria-label={label} onChange={event => {
          const selected = event.currentTarget.files?.[0]
          if (selected) onChange(selected)
          event.currentTarget.value = ''
        }} />
      <Stack direction='row' spacing={0.5} alignItems='center' sx={{ ml: 'auto' }}>
        <Button type='button' variant='outlined' disabled={disabled}
          startIcon={<FileUploadOutlined />} onClick={() => input.current?.click()}
          aria-label={`${file ? 'Replace' : 'Choose'} file for ${label}`}
          sx={{ bgcolor: 'background.paper', borderColor: 'grey.400', '&:hover': { bgcolor: 'grey.100' } }}>
          {file ? 'Replace' : 'Choose file'}
        </Button>
        {file && <IconButton type='button' size='small' disabled={disabled} aria-label={`Remove ${label} file`}
          onClick={() => onChange(null)}><Close fontSize='small' /></IconButton>}
      </Stack>
    </Stack>
  )
}

interface Props {
  stores: import("../../api/imports").M5Store[]
  disabled: boolean
  onBusy: (busy: boolean) => void
  onPreview: (batch: ImportBatch) => void
  onDraftChange: () => void
}

export function ImportUpload({ stores, disabled, onBusy, onPreview, onDraftChange }: Props) {
  const [sources, setSources] = useState<string[] | null>(null)
  const [source, setSource] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [m5, setM5] = useState(false)
  const [calendar, setCalendar] = useState<File | null>(null)
  const [prices, setPrices] = useState<File | null>(null)
  const [store, setStore] = useState('CA_1')
  const [selection, setItems] = useState<string | null>(null)
  const items = selection ?? stores.find(entry => entry.store === store.trim())?.items.join('\n') ?? ''
  const [headers, setHeaders] = useState<string[]>([])
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const [sourceError, setSourceError] = useState('')
  const [sourceRefresh, setSourceRefresh] = useState(0)
  const submitting = useRef(false)

  function changeFile(setter: (value: File | null) => void, value: File | null) {
    setter(value)
    setHeaders([])
    setMapping({})
    setError('')
    onDraftChange()
  }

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
    if (!file || (!m5 && !source) || disabled || submitting.current) return
    if (m5 && (!calendar || !prices || !items.trim())) return
    if (!m5 && file.size > 10 * 1024 * 1024) {
      setError('Choose a CSV file of at most 10 MiB.')
      return
    }
    setError('')
    submitting.current = true
    onBusy(true)
    try {
      const batch = m5
        ? await importsApi.previewM5(await m5Selection(file, calendar!, prices!, store.trim(), items))
        : await importsApi.preview(file, source, mapping)
      setHeaders([...new Set(batch.report.headers)].filter((header) => header.trim()))
      onPreview(batch)
    } catch (err) {
      setError(err instanceof Error && !('isAxiosError' in err) ? err.message : importError(err).message)
    } finally {
      submitting.current = false
      onBusy(false)
    }
  }

  return (
    <Paper elevation={0} sx={importPanel}>
      <Stack component='form' id='import-upload' spacing={2} onSubmit={submit}>
        <Typography variant='h6' sx={{ fontWeight: 700 }}>Upload CSV</Typography>
        <TextField select size='small' label='CSV format' disabled={disabled} value={m5 ? 'm5' : 'invoice'}
          onChange={event => {
            setM5(event.target.value === 'm5')
            setFile(null)
            setCalendar(null)
            setPrices(null)
            setMapping({})
            setHeaders([])
            setError('')
            onDraftChange()
          }}>
          <MenuItem value='invoice'>Invoice lines</MenuItem>
          <MenuItem value='m5'>M5 daily sales</MenuItem>
        </TextField>
        {m5 ? <>
          <Alert severity='info'>
            Select all three original M5 files. Only rows for the selected products and the calendar are sent.
            Existing sales are compared by store, item and date. Conflicts block the entire batch.
            Limit 50,000 item-days and 10 MiB per selection.
          </Alert>
          <TextField size='small' disabled={disabled} label='Store ID' value={store}
            helperText='Use the store ID in your files. Changing stores reloads the item list.'
            onChange={event => { setStore(event.target.value); setItems(null); onDraftChange() }} />
          <TextField multiline minRows={2} maxRows={6} disabled={disabled} label='Items and active catalog SKUs'
            helperText='Edit the prefilled list to select items. Use one item ID per line or item_id=SKU to link an active catalog product.'
            placeholder='FOODS_1_001=YOUR-SKU' value={items}
            onChange={event => { setItems(event.target.value); onDraftChange() }} />
        </> : <Typography variant='body2' color='text.secondary'>
          Use a UTF-8 CSV with complete invoices and active SKUs. Limit 10 MiB and 50,000 rows.
        </Typography>}
        {sourceError && <Alert severity='error' action={
          <Button color='inherit' size='small' onClick={() => setSourceRefresh((value) => value + 1)}>Retry</Button>
        }>{sourceError}</Alert>}
        {!m5 && sources?.length === 0 && <Alert severity='warning'>No import sources are configured.</Alert>}
        {error && <Alert severity='error'>{error}</Alert>}
        <TextField select fullWidth size='small' label='Import source' value={m5 ? 'm5' : source}
          disabled={m5 || disabled || !sources?.length}
          onChange={(event) => { setSource(event.target.value); onDraftChange() }}>
          {m5 && <MenuItem value='m5'>M5</MenuItem>}
          <MenuItem value='' disabled>Select a source</MenuItem>
          {sources?.map((option) => <MenuItem key={option} value={option}>{option}</MenuItem>)}
        </TextField>
        <Stack spacing={1}>
          {m5 && <>
            <CsvPicker label='Calendar' hint='calendar.csv' file={calendar} disabled={disabled}
              onChange={value => changeFile(setCalendar, value)} />
            <CsvPicker label='Weekly prices' hint='sell_prices.csv' file={prices} disabled={disabled}
              onChange={value => changeFile(setPrices, value)} />
          </>}
          <CsvPicker label={m5 ? 'Daily sales' : 'Sales invoices'} file={file} disabled={disabled}
            hint={m5 ? 'sales_train_evaluation.csv or sales_train_validation.csv' : 'Choose a UTF-8 CSV file'}
            onChange={value => changeFile(setFile, value)} />
        </Stack>
        {!m5 && headers.length > 0 && <>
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
          <Button type='submit' variant='contained' disabled={disabled || !file || (!m5 && !source) ||
            (m5 && (!calendar || !prices || !items.trim() || !store.trim()))}>
            {m5 ? 'Upload and preview M5 files' : headers.length ? 'Preview CSV again' : 'Preview CSV'}
          </Button>
          {!m5 && <Button component='a' download='historical-sales-template.csv'
            href={`data:text/csv;charset=utf-8,${encodeURIComponent(template)}`}>Download CSV template</Button>}
        </Stack>
      </Stack>
    </Paper>
  )
}
