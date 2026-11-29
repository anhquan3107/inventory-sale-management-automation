# Historical sales CSV preview

Active administrators can submit a preview, inspect its validation report, and commit a
ready batch. Preview writes staging data only. Commit records historical sales and
leaves current stock, inventory logs, and forecast coverage untouched.

## Requests

- `POST /imports/preview` accepts the UTF-8 CSV bytes as the request body with
  `Content-Type: text/csv` and `X-Import-Source: business-sales`.
- Override the source allowlist with the comma-separated `SALES_IMPORT_SOURCES`
  backend environment variable. Keep identifiers stable across exports.
- Optionally send `X-Import-Filename` as a printable filename without a path and
  `X-Import-Mapping` as a JSON object mapping canonical fields to exact CSV headers,
  for example `{"invoice_no":"Invoice Number"}`. Use JSON Unicode escapes for
  non-ASCII headers in the mapping header. Omit the mapping for canonical CSVs.
- `GET /imports` lists current previews and committed batches. `GET /imports/{id}` returns the batch report,
  and `GET /imports/{id}/rows` returns normalized rows and their diagnostics.
  List endpoints accept `limit` and `offset` and return `next_offset`.
- `POST /imports/{id}/commit` commits a ready preview. Send JSON with a
  `request_key`, for example `{"request_key":"review-001"}`.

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

Uncommitted previews expire after seven days and disappear from the API. New previews clean up
expired batches in bounded groups. The API stores normalized mapped data and
diagnostics, plus the file checksum and metadata.

## Verify a commit in Swagger

Use a local development database with Alembic revision `a0d12eabc904` applied.
Re-upload previews created before this revision so that the server can verify the
reviewed rows at commit time.

1. Authorize in Swagger and upload the template using active SKUs. Copy the ID
   from the `ready` preview and review its rows.
2. Open `POST /imports/{batch_id}/commit`, enter that ID and a request key, then
   execute. Expect HTTP 200 and status `committed`. For the template with new
   invoices, the summary has two imported invoices, three items, and a total of `70.90`.
3. Repeat with the same ID and key as the same admin to retrieve the original result.
   Preview the file again under the same source and commit the new batch to see two
   duplicate invoices and zero new sales.
4. Change the quantity in one of the previously imported invoices. Preview and
   commit it under the same source. Expect HTTP 409 with `invoice_conflict`; the
   entire batch stays uncommitted.

Invoice identity is the pair of configured source and source invoice number.
The file checksum records provenance. Overlapping exports may have different
checksums and still contain the same business invoices.
