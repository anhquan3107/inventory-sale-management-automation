from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
from typing import Literal
from uuid import uuid4

from sqlalchemy import and_, delete, insert, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.forecast_evidence import ForecastCoverage
from models.product import Product
from models.sales_import import ImportBatch, ImportInvoice, ImportRow
from models.sales_item import SalesItem
from models.sales_order import SalesOrder
from schemas.sales_import import CoverageConfirmation
from services import m5_import
from services.import_validation import (
    Invoice, Issue, MAX_COLUMNS, MAX_HEADER, MAX_IDENTIFIER, SalesLine, validate_sales_csv,
)


PREVIEW_LIFETIME = timedelta(days=7)
PREVIEW_STATUSES = ("ready", "blocked")
PARSER_VERSION = 2


class ImportCommitError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def visible_imports(now: datetime):
    return or_(ImportBatch.status == "committed", and_(*active_previews(now)))


def active_previews(now: datetime):
    return (
        ImportBatch.status.in_(PREVIEW_STATUSES),
        ImportBatch.expires_at > now,
    )


def _validation_fingerprint(rows) -> str:
    payload = json.dumps(list(rows), sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode()).hexdigest()


def stage_m5(db, data, user_id):
    observations, info, mapping, existing = m5_import.prepare(db, data)
    ranges = m5_import.windows(observations, existing)
    counts, changes, _ = m5_import.compare(db, observations, info, existing)
    batch_id = str(uuid4())
    rows = []
    for number, line in enumerate(observations, 1):
        issues = []
        if line["classification"] == "conflicting":
            reason = f"Saved {line['saved_quantity']} units"
            if line["saved_price"]:
                reason += f" at {line['saved_price']} each"
            field = "quantity" if line["quantity"] != line["saved_quantity"] else "unit_price"
            issues.append(asdict(Issue("m5_conflict", reason + ". Check the source data.", number, field)))
        rows.append({"batch_id": batch_id, "row_number": number, "normalized": line, "issues": issues})
    errors = sum(bool(row["issues"]) for row in rows)
    now = datetime.now(timezone.utc)
    report = {"headers": list(observations[0]), "row_count": len(rows), "valid_row_count": len(rows) - errors,
              "eligible_invoice_count": counts["new"], "invoice_breakdown": counts,
              "error_count": errors, "warning_count": 0, "issues": [], "m5_data": info,
              "m5": {"store": info["config"]["store_id"], "items": len(mapping), "new_days": len(changes),
                     "first": min(a for a, _ in ranges.values()).isoformat(),
                     "last": max(b for _, b in ranges.values()).isoformat()}}
    batch = ImportBatch(id=batch_id, source_system="m5", file_name=f"M5-{report['m5']['store']}.csv",
        file_sha256=sha256(data).hexdigest(), parser_version=PARSER_VERSION, mapping=mapping,
        status="blocked" if errors else "ready", report=report, uploaded_by_user_id=user_id,
        created_at=now, expires_at=now + PREVIEW_LIFETIME)
    return _save_preview(db, batch, rows)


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
    ready = result.ready
    invoice_breakdown = None
    issues = list(result.issues)
    if ready:
        invoice_breakdown = {"new": 0, "duplicate": 0, "conflicting": 0}
        for invoice, status, message in _classify_invoices(db, source_system, result.invoices):
            invoice_breakdown[status] += 1
            if status == "conflicting":
                issues.append(Issue(
                    "invoice_conflict", message,
                    invoice.lines[0].row, "invoice_no",
                ))
        ready = invoice_breakdown["conflicting"] == 0
    batch_id = str(uuid4())
    batch_issues = []
    row_issues = defaultdict(list)
    row_numbers = {number for number, _ in result.rows}
    for issue in issues:
        if issue.row in row_numbers:
            row_issues[issue.row].append(asdict(issue))
        else:
            batch_issues.append(asdict(issue))

    report = {
        "headers": [header for header in result.headers[:MAX_COLUMNS] if len(header) <= MAX_HEADER],
        "row_count": result.row_count,
        "valid_row_count": sum(row is not None for _, row in result.rows),
        "eligible_invoice_count": len(result.invoices),
        "invoice_breakdown": invoice_breakdown,
        "error_count": sum(not issue.warning for issue in issues),
        "warning_count": sum(issue.warning for issue in issues),
        "issues": batch_issues,
    }
    batch = ImportBatch(
        id=batch_id, source_system=source_system, file_name=file_name,
        file_sha256=sha256(data).hexdigest(), parser_version=PARSER_VERSION,
        mapping=mapping, status="ready" if ready else "blocked", report=report,
        uploaded_by_user_id=user_id, created_at=now, expires_at=now + PREVIEW_LIFETIME,
    )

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
    return _save_preview(db, batch, rows)


def _save_preview(db, batch, rows):
    expired = select(ImportBatch.id).where(
        ImportBatch.status.in_(PREVIEW_STATUSES), ImportBatch.expires_at <= batch.created_at,
    ).order_by(ImportBatch.expires_at, ImportBatch.id).limit(10).with_for_update(skip_locked=True)
    db.execute(delete(ImportBatch).where(ImportBatch.id.in_(expired)))
    if batch.status == "ready":
        batch.report["validation_fingerprint"] = _validation_fingerprint(
            (row["row_number"], row["normalized"]) for row in rows
        )
    db.add(batch)
    db.flush()
    for start in range(0, len(rows), 1000):
        db.execute(insert(ImportRow), rows[start:start + 1000])
    db.commit()
    return batch


def commit_preview(
    db: Session, batch_id: str, request_key: str, user_id: int,
    coverage: list[CoverageConfirmation] | None = None,
) -> ImportBatch:
    declarations = sorted(coverage or [], key=lambda entry: entry.product_id)
    coverage_fingerprint = _validation_fingerprint(
        entry.model_dump(mode="json") for entry in declarations
    ) if declarations else None
    try:
        batch = db.scalar(select(ImportBatch).where(ImportBatch.id == batch_id).with_for_update())
        if batch is None:
            raise ImportCommitError(404, "batch_not_found", "Import preview was not found or has expired.")
        if batch.status == "committed":
            if batch.commit_request_key == request_key and batch.committed_by_user_id == user_id:
                if (batch.commit_summary or {}).get("coverage_fingerprint") != coverage_fingerprint:
                    raise ImportCommitError(409, "commit_payload_changed", "Retry with the original coverage declarations.")
                db.commit()
                return batch
            raise ImportCommitError(409, "already_committed", "This batch was already committed.")

        now = datetime.now(timezone.utc)
        expires_at = batch.expires_at
        if expires_at.tzinfo is None:  # SQLite returns naive timestamps for timezone-aware columns.
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            raise ImportCommitError(404, "batch_not_found", "Import preview was not found or has expired.")
        if batch.status != "ready":
            raise ImportCommitError(409, "batch_not_ready", "Correct the CSV and create a new preview.")
        if batch.parser_version != PARSER_VERSION:
            raise ImportCommitError(409, "stale_preview", "The preview format changed. Upload the CSV again.")

        rows = db.execute(select(ImportRow.row_number, ImportRow.normalized).where(
            ImportRow.batch_id == batch_id,
        ).order_by(ImportRow.row_number)).tuples().all()
        if not rows or _validation_fingerprint([list(row) for row in rows]) != batch.report.get("validation_fingerprint"):
            raise ImportCommitError(409, "stale_preview", "The reviewed data changed. Upload the CSV again.")

        if batch.source_system == "m5":
            if declarations or "m5_data" not in batch.report:
                raise ImportCommitError(409, "invalid_m5", "Use the M5 preview with automatic coverage.")
            lines = [line for _, line in rows]
            m5_import.lock_store_orders(db)
            _lock_products(db, {line["product_id"]: line["sku"] for line in lines})
            try:
                summary = m5_import.commit(db, batch, lines, _coverage_snapshot)
            except ValueError as error:
                raise ImportCommitError(409, "m5_conflict", str(error)) from error
            return _finish_commit(db, batch, user_id, request_key, summary)

        invoices, expected_products = _reviewed_invoices(rows)
        for entry in declarations:
            if entry.product_id not in expected_products or entry.observed_through >= now.date():
                raise ImportCommitError(
                    422, "invalid_coverage",
                    "Declare coverage for products in the preview and only through a completed UTC day.",
                )
        _lock_products(db, expected_products)
        new_invoices = []
        for invoice, status, message in _classify_invoices(db, batch.source_system, tuple(invoices.values())):
            if status == "new":
                new_invoices.append(invoice)
            elif status == "conflicting":
                raise ImportCommitError(409, "invoice_conflict", message)

        orders = [
            SalesOrder(
                order_date=invoice.order_date, sales_channel=invoice.sales_channel, total_amount=invoice.total,
                external_reference=f"IMPORT:{batch.source_system}:{sha256(invoice.number.encode()).hexdigest()}",
            )
            for invoice in new_invoices
        ]
        db.add_all(orders)
        db.flush()
        item_count = 0
        total = Decimal("0.00")
        for invoice, order in zip(new_invoices, orders, strict=True):
            db.add(ImportInvoice(
                source_system=batch.source_system, invoice_no=invoice.number, fingerprint=invoice.fingerprint,
                sales_order_id=order.id, batch_id=batch_id,
            ))
            for line in invoice.lines:
                db.add(SalesItem(
                    sales_order_id=order.id, product_id=line.product_id,
                    quantity=line.quantity, unit_price=line.unit_price, line_total=line.total,
                ))
            item_count += len(invoice.lines)
            total += invoice.total

        if declarations:
            db.flush()
        coverage_changes = [
            _apply_coverage(db, batch, entry, user_id, now)
            for entry in declarations
        ]
        coverage_changes.extend(_revise_backfilled_coverage(
            db, batch, new_invoices, {entry.product_id for entry in declarations}, user_id, now,
        ))
        return _finish_commit(db, batch, user_id, request_key, {
            "imported_invoices": len(new_invoices), "duplicate_invoices": len(invoices) - len(new_invoices),
            "imported_items": item_count, "imported_total": format(total, ".2f"),
            "coverage_changes": coverage_changes, "coverage_fingerprint": coverage_fingerprint,
        })
    except IntegrityError as error:
        db.rollback()
        raise ImportCommitError(
            409, "commit_integrity_conflict", "A conflicting record prevented the import. Review and retry the preview.",
        ) from error
    except Exception:
        db.rollback()
        raise


def _finish_commit(db, batch, user_id, request_key, summary):
    batch.status = "committed"
    batch.committed_at = datetime.now(timezone.utc)
    batch.committed_by_user_id = user_id
    batch.commit_request_key = request_key
    batch.commit_summary = summary
    db.commit()
    return batch


def _coverage_snapshot(coverage: ForecastCoverage) -> dict:
    return {
        "observed_from": coverage.observed_from.isoformat(),
        "observed_through": coverage.observed_through.isoformat(),
        "source": coverage.source,
        "dataset_version": coverage.dataset_version,
        "configuration": coverage.configuration,
    }


def _revise_backfilled_coverage(
    db: Session, batch: ImportBatch, invoices: list[Invoice],
    declared_products: set[int], user_id: int, now: datetime,
) -> list[dict]:
    dates_by_product = defaultdict(set)
    for invoice in invoices:
        sale_date = invoice.order_date.astimezone(timezone.utc).date()
        for line in invoice.lines:
            if line.product_id not in declared_products:
                dates_by_product[line.product_id].add(sale_date)

    changes = []
    product_ids = sorted(dates_by_product)
    # commit_preview already holds the product locks used by coverage writers.
    for start in range(0, len(product_ids), 1000):
        coverages = db.scalars(select(ForecastCoverage).where(
            ForecastCoverage.product_id.in_(product_ids[start:start + 1000]),
        ).order_by(ForecastCoverage.product_id))
        for coverage in coverages:
            if not any(
                coverage.observed_from <= day <= coverage.observed_through
                for day in dates_by_product[coverage.product_id]
            ):
                continue
            previous = _coverage_snapshot(coverage)
            configuration = coverage.configuration
            recorded_ids = configuration.get("sales_import_batch_ids")
            batch_ids = {value for value in recorded_ids if isinstance(value, str)} if isinstance(recorded_ids, list) else set()
            batch_ids.add(batch.id)
            coverage.dataset_version = f"import:{batch.id}"
            coverage.configuration = {
                **configuration,
                "previous_dataset_version": previous["dataset_version"],
                "sales_import_batch_ids": sorted(batch_ids),
                "last_data_revision": {
                    "reason": "historical_sales_backfill",
                    "batch_id": batch.id,
                    "source_system": batch.source_system,
                    "committed_by_user_id": user_id,
                    "recorded_at": now.isoformat(),
                },
            }
            changes.append({
                "product_id": coverage.product_id, "previous": previous, "current": _coverage_snapshot(coverage),
            })
    return changes


def _apply_coverage(
    db: Session, batch: ImportBatch, entry: CoverageConfirmation,
    user_id: int, now: datetime,
) -> dict:
    # The product lock also serializes initial declarations and the existing forecast PUT.
    coverage = db.scalar(select(ForecastCoverage).where(
        ForecastCoverage.product_id == entry.product_id,
    ).with_for_update())
    first, last = entry.observed_from, entry.observed_through
    previous = _coverage_snapshot(coverage) if coverage else None
    if coverage:
        if coverage.source != batch.source_system:
            raise ImportCommitError(409, "coverage_source_conflict", "Existing coverage belongs to a different source.")
        if (first - coverage.observed_through).days > 1 or (coverage.observed_from - last).days > 1:
            raise ImportCommitError(409, "coverage_gap", "The confirmed window leaves a gap in existing coverage.")
        first = min(first, coverage.observed_from)
        last = max(last, coverage.observed_through)

    start = datetime.combine(first, time.min, timezone.utc)
    stop = datetime.combine(last + timedelta(days=1), time.min, timezone.utc)
    sale_sources = select(ImportInvoice.batch_id, ImportInvoice.source_system).select_from(SalesItem).join(
        SalesOrder, SalesOrder.id == SalesItem.sales_order_id,
    ).outerjoin(ImportInvoice, ImportInvoice.sales_order_id == SalesOrder.id).where(
        SalesItem.product_id == entry.product_id, SalesOrder.order_date >= start, SalesOrder.order_date < stop,
    ).distinct()
    import_ids = []
    for sale_batch_id, source in db.execute(sale_sources):
        if source != batch.source_system:
            raise ImportCommitError(
                409, "coverage_mixed_sales", "The coverage window includes sales outside this import source.",
            )
        import_ids.append(sale_batch_id)

    if coverage is None:
        coverage = ForecastCoverage(product_id=entry.product_id)
        db.add(coverage)
    coverage.observed_from = first
    coverage.observed_through = last
    coverage.source = batch.source_system
    coverage.dataset_version = f"import:{batch.id}"
    coverage.configuration = {
        "confirmation": entry.model_dump(mode="json"),
        "confirmed_by_user_id": user_id,
        "confirmed_at": now.isoformat(),
        "confirmation_batch_id": batch.id,
        "sales_import_batch_ids": sorted(import_ids),
        "previous_dataset_version": previous["dataset_version"] if previous else None,
    }
    return {"product_id": entry.product_id, "previous": previous, "current": _coverage_snapshot(coverage)}


def _reviewed_invoices(rows) -> tuple[dict[str, Invoice], dict[int, str]]:
    lines = defaultdict(list)
    headers = {}
    expected_products = {}
    for row_number, row in rows:
        number = row["invoice_no"]
        headers[number] = (datetime.fromisoformat(row["order_date"]), row["sales_channel"])
        lines[number].append(SalesLine(
            row_number, row["sku"], row["product_id"], row["quantity"],
            Decimal(row["unit_price"]), row["source_line_id"] or "",
        ))
        expected_products[row["product_id"]] = row["sku"]
    return {
        number: Invoice(number, *headers[number], tuple(invoice_lines))
        for number, invoice_lines in lines.items()
    }, expected_products


def _lock_products(db: Session, expected_products: dict[int, str]) -> None:
    ids = sorted(expected_products)
    for start in range(0, len(ids), 1000):
        chunk = ids[start:start + 1000]
        current = dict(db.execute(select(Product.id, Product.sku).where(
            Product.id.in_(chunk), Product.is_active.is_(True),
        ).order_by(Product.id).with_for_update()).tuples().all())
        if current != {product_id: expected_products[product_id] for product_id in chunk}:
            raise ImportCommitError(409, "stale_products", "A mapped product changed. Upload the CSV again.")


def _invoice_conflict_message(number: str) -> str:
    return f"Invoice {number!r} differs from the previously imported invoice. Review the source export."


def _classify_invoices(
    db: Session, source_system: str, invoices: tuple[Invoice, ...],
) -> list[tuple[Invoice, Literal["new", "duplicate", "conflicting"], str]]:
    ordered = sorted(invoices, key=lambda invoice: invoice.number)
    numbers = [invoice.number for invoice in ordered]
    existing = {}
    for start in range(0, len(numbers), 1000):
        existing.update(db.execute(select(ImportInvoice.invoice_no, ImportInvoice.fingerprint).where(
            ImportInvoice.source_system == source_system, ImportInvoice.invoice_no.in_(numbers[start:start + 1000]),
        )).tuples().all())
    m5_ids = set(db.scalars(select(ForecastCoverage.product_id).where(ForecastCoverage.source == "m5")))
    classified = []
    for invoice in ordered:
        previous = existing.get(invoice.number)
        if invoice.number.startswith("M5/") or any(line.product_id in m5_ids for line in invoice.lines):
            classified.append((invoice, "conflicting", "Use M5 daily sales for M5 products and store-day references."))
        elif previous is None:
            classified.append((invoice, "new", ""))
        elif previous == invoice.fingerprint:
            classified.append((invoice, "duplicate", ""))
        else:
            classified.append((invoice, "conflicting", _invoice_conflict_message(invoice.number)))
    return classified
