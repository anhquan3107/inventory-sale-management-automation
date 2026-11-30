# Historical sales CSV preview

Active administrators can submit a preview, inspect its validation report, and commit a
ready batch. Preview writes staging data only. Commit records historical sales and
leaves current stock and inventory logs untouched. Coverage dates change only
with explicit confirmation. New sales inside a confirmed window advance its
dataset revision and record the backfill in the audit.

## Requests

- `GET /imports/sources` returns the configured source IDs in sorted order, for
  example `{"sources":["business-sales"]}`. Use these IDs for the source selector
  and the `X-Import-Source` upload header.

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
The report's `invoice_breakdown` shows `new`, `duplicate`, and `conflicting` invoice
counts as of preview. A conflicting invoice blocks the batch and adds an
`invoice_conflict` issue to its first row. The breakdown is null for structurally
invalid files and older previews. Commit rechecks invoice identities and reports the
final counts in `commit_summary`.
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
4. Change the quantity in one of the previously imported invoices and preview it
   under the same source. Expect HTTP 201 with status `blocked`, one conflicting
   invoice, and an `invoice_conflict` row issue.

Invoice identity is the pair of configured source and source invoice number.
The file checksum records provenance. Overlapping exports may have different
checksums and still contain the same business invoices.

## Optional coverage confirmation

In Swagger, add `coverage` to the commit body. Use a product ID from the preview
rows. Confirm only a period with complete recorded sales, including zero-sales
days, during which the product was tracked and available. The confirmation does
not establish that the product never stocked out.

```json
{
  "request_key": "coverage-review-001",
  "coverage": [{
    "product_id": 1,
    "observed_from": "2026-11-16",
    "observed_through": "2026-11-22",
    "product_tracked_from": "2026-11-16",
    "confirms_complete_sales": true,
    "confirms_product_tracked": true,
    "assumptions": "Full export reconciled against daily sales records."
  }]
}
```

Dates are UTC and inclusive. The window must end before the current UTC day.
Existing windows can be extended with overlapping or adjacent confirmations from
the same source. Windows containing sales outside that source are rejected.
An invalid declaration rolls back the entire commit. Correct the declaration or
omit coverage to commit sales alone.

`coverage_changes` shows the previous and current windows, the revision, the
administrator's attestation, and the contributing import batch IDs. Retrying a
committed batch requires the same coverage payload and request key. A fresh
duplicate-only batch can add coverage without inserting sales again.
