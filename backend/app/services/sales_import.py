from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from models.product import Product
from models.sales_import import ImportBatch, ImportRow
from services.import_validation import MAX_COLUMNS, MAX_HEADER, MAX_IDENTIFIER, validate_sales_csv


PREVIEW_LIFETIME = timedelta(days=7)
PREVIEW_STATUSES = ("ready", "blocked")
PARSER_VERSION = 1


def active_previews(now: datetime):
    return (
        ImportBatch.status.in_(PREVIEW_STATUSES),
        ImportBatch.expires_at > now,
    )


def stage_preview(
    db: Session,
    data: bytes,
    source_system: str,
    file_name: str | None,
    mapping: dict[str, str],
    user_id: int,
) -> ImportBatch:
    now = datetime.now(timezone.utc)

    def lookup_products(skus: set[str]) -> dict[str, int]:
        candidates = sorted(sku for sku in skus if 0 < len(sku) <= MAX_IDENTIFIER)
        products = {}
        for start in range(0, len(candidates), 1000):
            products.update(db.execute(
                select(Product.sku, Product.id).where(
                    Product.is_active.is_(True), Product.sku.in_(candidates[start:start + 1000]),
                )
            ).tuples().all())
        return products

    result = validate_sales_csv(data, lookup_products, mapping, now=now)
    batch_id = str(uuid4())
    batch_issues = []
    row_issues = defaultdict(list)
    row_numbers = {number for number, _ in result.rows}
    for issue in result.issues:
        if issue.row in row_numbers:
            row_issues[issue.row].append(asdict(issue))
        else:
            batch_issues.append(asdict(issue))

    report = {
        "headers": [header for header in result.headers[:MAX_COLUMNS] if len(header) <= MAX_HEADER],
        "row_count": result.row_count,
        "valid_row_count": sum(row is not None for _, row in result.rows),
        "eligible_invoice_count": len(result.invoices),
        "error_count": sum(not issue.warning for issue in result.issues),
        "warning_count": sum(issue.warning for issue in result.issues),
        "issues": batch_issues,
    }
    batch = ImportBatch(
        id=batch_id, source_system=source_system, file_name=file_name,
        file_sha256=sha256(data).hexdigest(), parser_version=PARSER_VERSION,
        mapping=mapping, status="ready" if result.ready else "blocked", report=report,
        uploaded_by_user_id=user_id, created_at=now, expires_at=now + PREVIEW_LIFETIME,
    )

    expired = select(ImportBatch.id).where(
        ImportBatch.status.in_(PREVIEW_STATUSES), ImportBatch.expires_at <= now,
    ).order_by(ImportBatch.expires_at, ImportBatch.id).limit(10).with_for_update(skip_locked=True)
    db.execute(delete(ImportBatch).where(ImportBatch.id.in_(expired)))
    db.add(batch)
    db.flush()
    rows = []
    for number, row in result.rows:
        normalized = None
        if row is not None:
            line = row.line
            normalized = {
                "invoice_no": row.invoice_no, "order_date": row.order_date.isoformat(),
                "sales_channel": row.sales_channel, "sku": line.sku, "product_id": line.product_id,
                "quantity": line.quantity, "unit_price": format(line.unit_price, ".2f"),
                "line_total": format(line.total, ".2f"), "source_line_id": line.source_line_id or None,
            }
        rows.append({"batch_id": batch_id, "row_number": number,
                     "normalized": normalized, "issues": row_issues.get(number, [])})
    for start in range(0, len(rows), 1000):
        db.execute(insert(ImportRow), rows[start:start + 1000])
    db.commit()
    return batch
