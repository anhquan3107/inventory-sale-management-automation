# Historical sales CSV preview

Active administrators can submit a preview and inspect its validation report. A preview
writes staging data only. It does not commit sales, deduct inventory, or declare coverage.

## Requests

- `POST /imports/preview` accepts the UTF-8 CSV bytes as the request body with
  `Content-Type: text/csv` and `X-Import-Source: business-sales`.
- Override the source allowlist with the comma-separated `SALES_IMPORT_SOURCES`
  backend environment variable. Keep identifiers stable across exports.
- Optionally send `X-Import-Filename` as a printable filename without a path and
  `X-Import-Mapping` as a JSON object mapping canonical fields to exact CSV headers,
  for example `{"invoice_no":"Invoice Number"}`. Use JSON Unicode escapes for
  non-ASCII headers in the mapping header. Omit the mapping for canonical CSVs.
- `GET /imports` lists current previews. `GET /imports/{id}` returns the batch report,
  and `GET /imports/{id}/rows` returns normalized rows and their diagnostics.
  List endpoints accept `limit` and `offset` and return `next_offset`.

Include the usual administrator bearer token. Preview creation returns HTTP 201 for a
staged `ready` or `blocked` batch. Check the status and report before proceeding.
Issues that apply to the whole file appear on the batch. Issues attached to data records
appear on the row report. Row numbers refer to the first physical line of a record.

## CSV template

```csv
invoice_no,sku,quantity,unit_price,order_date,sales_channel,source_line_id
000123,IMPORT-COF-001,2,12.50,2026-11-16T10:00:00Z,ONLINE,1
000123,IMPORT-TEA-001,1,8.40,2026-11-16T10:00:00Z,ONLINE,2
000124,IMPORT-COF-001,3,12.50,2026-11-18T11:00:00Z,OFFLINE,1
```

Use active catalog SKUs and export complete invoices. The optional `source_line_id`
distinguishes repeated lines. Identifiers are trimmed and matched case-sensitively.
Limits are 10 MiB, 50,000 data rows, 64 columns, 256 characters per header, and 4,096
characters per data cell. Quantity is a positive integer capped at 1,000,000. Prices may
have up to two fractional digits. Dates must carry an explicit UTC offset or `Z`.

Previews expire after seven days and disappear from the API. New previews clean up
expired batches in bounded groups. The API stores normalized mapped data and
diagnostics, plus the file checksum and metadata.

The preview needs Alembic revision `99d12eabc903` on the target database before use.
