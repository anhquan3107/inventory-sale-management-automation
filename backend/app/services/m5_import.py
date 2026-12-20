"""Review M5 observations, including zeroes, against the canonical store/day orders."""
import csv
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text

from models.forecast_evidence import ForecastCoverage
from models.product import Product
from models.sales_import import ImportInvoice
from models.sales_item import SalesItem
from models.sales_order import M5_ORDER_PREFIX, SalesOrder
from services.import_validation import MAX_AMOUNT, MAX_QUANTITY, MAX_ROWS
from utils.scripts.import_m5 import load_m5
from utils.scripts.m5_sales import sales_configuration


class M5Upload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    store: str = Field(pattern=r"^[A-Z]{2}_[1-9][0-9]*$", max_length=32)
    items: dict[str, str] = Field(min_length=1, max_length=100)
    calendar: str
    sales: str
    prices: str


def catalog(db):
    groups = {}
    for coverage, product in db.execute(select(ForecastCoverage, Product).join(
            Product, Product.id == ForecastCoverage.product_id).where(ForecastCoverage.source == "m5")):
        config = coverage.configuration
        store, item = config.get("store_id"), config.get("item_id")
        if not store or not item:
            continue
        group = groups.setdefault(store, {"store": store, "items": [], "seeded": [], "orders": 0})
        if product.is_active:
            group["items"].append(item)
        if config.get("files") and not config.get("upload_origin"):
            group["seeded"].append(product.id)
    for store, group in groups.items():
        ids = group.pop("seeded")
        group["items"].sort()
        group["seed_products"] = len(ids)
        if ids:
            group["orders"] = db.scalar(select(func.count(func.distinct(SalesOrder.id))).join(
                SalesItem, SalesItem.sales_order_id == SalesOrder.id).outerjoin(
                ImportInvoice, ImportInvoice.sales_order_id == SalesOrder.id).where(
                SalesItem.product_id.in_(ids), ImportInvoice.sales_order_id.is_(None),
                SalesOrder.external_reference.startswith(f"M5/{store}/", autoescape=True)))
    return list(groups.values())


def parse_upload(data):
    upload = M5Upload.model_validate_json(data)
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", key) or len(sku) > 160 or "\0" in sku
           for key, sku in upload.items.items()):
        raise ValueError("Check M5 item IDs and catalog SKUs.")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        for name, content in (("calendar.csv", upload.calendar), ("sales_train_evaluation.csv", upload.sales),
                              ("sell_prices.csv", upload.prices)):
            path = root / name
            path.write_text(content, encoding="utf-8")
            with path.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, strict=True)
                header = next(reader, [])
                if name.startswith("sales"):
                    days = [key for key in header if key.startswith("d_")]
                    if len(days) * len(upload.items) > MAX_ROWS or any(
                            not re.fullmatch(r"d_[1-9][0-9]{0,4}", key) for key in days):
                        raise ValueError("Select fewer items or check day columns (50,000 item-days maximum).")
                for row in reader:
                    if len(row) != len(header) or any(len(cell) > 160 or "\0" in cell for cell in row):
                        raise ValueError(f"Invalid {name} row {reader.line_num}.")
        dataset = load_m5(root, upload.store, len(upload.items), items=list(upload.items))
    if dataset["observed_through"] >= datetime.now(timezone.utc).date():
        raise ValueError("M5 coverage requires completed UTC days.")
    return upload, dataset


def resolve(db, store, items, lock=False):
    targets = select(Product.id).where(Product.sku.in_([sku or item for item, sku in items.items()]))
    query = select(ForecastCoverage).where(
        (ForecastCoverage.configuration["store_id"].as_string() == store) |
        ForecastCoverage.product_id.in_(targets))
    if lock:
        query = query.order_by(ForecastCoverage.product_id).with_for_update().execution_options(populate_existing=True)
    by_item, covered = {}, {}
    for coverage in db.scalars(query):
        covered[coverage.product_id] = coverage
        cfg = coverage.configuration
        item = cfg.get("item_id")
        if coverage.source == "m5" and cfg.get("store_id") == store and item in items:
            if item in by_item or cfg.get("history_store") != "sales_items":
                raise ValueError(f"Ambiguous or unsupported M5 history for {store}/{item}.")
            by_item[item] = coverage
    products = {}
    for item, sku in items.items():
        existing = by_item.get(item)
        product = db.get(Product, existing.product_id) if existing else db.scalar(
            select(Product).where(Product.sku == (sku or item)))
        if not product or not product.is_active:
            raise ValueError(f"No active match for {store}/{item}. Supply item_id=SKU or create the product first.")
        if (sku and sku != product.sku) or (not existing and product.id in covered):
            raise ValueError(f"{item} conflicts with an existing product mapping or coverage source.")
        if not existing and db.scalar(select(SalesItem.id).where(SalesItem.product_id == product.id).limit(1)):
            raise ValueError(f"{item} needs a separate catalog SKU without unrelated sales.")
        products[item] = product
    if len({p.id for p in products.values()}) != len(items):
        raise ValueError("Map each M5 item to a distinct product.")
    return products, by_item


def prepare(db, data):
    upload, dataset = parse_upload(data)
    products, existing = resolve(db, upload.store, upload.items)
    config = sales_configuration(dataset)
    config["files_scope"] = "selected CSV rows"
    rows, metadata = [], {}
    for item in dataset["items"]:
        key = item["item_id"]
        product = products[key]
        prices = {r["week_start"]: r for r in dataset["prices"][key]}
        metadata[key] = {"item_id": key, "state_id": item["state"], "dept_id": item["department"],
                         "cat_id": item["category"], "checksum": dataset["checksum"]}
        # Include leading zeroes inside an existing window to detect a removed first sale.
        start = item["observed_from"]
        if key in existing:
            for field in ("cat_id", "dept_id", "state_id"):
                saved = existing[key].configuration.get(field)
                if saved and saved != metadata[key][field]:
                    raise ValueError(f"Changed {field} for {key}. Check the selected store and product.")
            start = min(start, max(existing[key].observed_from, date.fromisoformat(config["raw_observed_from"])))
        for index in range((dataset["observed_through"] - start).days + 1):
            day = start + timedelta(days=index)
            offset = (day - item["observed_from"]).days
            units = item["quantities"][offset] if offset >= 0 else 0
            price_row = prices.get(day - timedelta(days=(day.weekday() - 5) % 7))
            price = price_row["sell_price"] if price_row else Decimal(0)
            if units > MAX_QUANTITY or price != price.quantize(Decimal(".01")) or price * units > MAX_AMOUNT:
                raise ValueError(f"Unsupported quantity, price precision or total for {key} on {day}.")
            rows.append({"invoice_no": f"M5/{upload.store}/{day}", "source_line_id": key,
                         "sku": product.sku, "product_id": product.id, "quantity": units,
                         "unit_price": format(price, ".2f"), "line_total": format(price * units, ".2f"),
                         "order_date": f"{day}T12:00:00+00:00", "sales_channel": "OFFLINE",
                         "wm_yr_wk": price_row["wm_yr_wk"] if price_row else None})
    info = {"config": config, "metadata": metadata, "version": dataset["version"]}
    return rows, info, {item: p.sku for item, p in products.items()}, existing


def compare(db, rows, info, existing, lock=False):
    store = info["config"]["store_id"]
    prefix = f"{M5_ORDER_PREFIX}{store}/"
    first, last = min(r["invoice_no"] for r in rows), max(r["invoice_no"] for r in rows)
    scope = (SalesOrder.external_reference.startswith(prefix, autoescape=True),
             SalesOrder.external_reference.between(first, last))
    query = select(SalesOrder).where(*scope)
    if lock:
        query = query.order_by(SalesOrder.id).with_for_update()
    orders = {order.external_reference: order for order in db.scalars(query)}
    saved = {}
    for ref, pid, qty, price in db.execute(select(SalesOrder.external_reference, SalesItem.product_id,
            SalesItem.quantity, SalesItem.unit_price).join(SalesItem, SalesItem.sales_order_id == SalesOrder.id)
            .where(*scope, SalesItem.product_id.in_({r["product_id"] for r in rows}))):
        if (ref, pid) in saved:
            raise ValueError(f"Multiple saved lines for product {pid} on {ref}.")
        saved[ref, pid] = qty, price
    counts = {"new": 0, "duplicate": 0, "conflicting": 0}
    days, changes, totals = {}, [], defaultdict(Decimal)
    for line in rows:
        ref, pid = line["invoice_no"], line["product_id"]
        day = date.fromisoformat(line["order_date"][:10])
        coverage = existing.get(line["source_line_id"])
        known = coverage and coverage.observed_from <= day <= coverage.observed_through
        previous = saved.get((ref, pid))
        units = line["quantity"]
        if previous or known:
            matches = previous == (units, Decimal(line["unit_price"])) if previous else units == 0
            status = "duplicate" if matches else "conflicting"
            if not matches:
                line["saved_quantity"] = previous[0] if previous else 0
                line["saved_price"] = format(previous[1], ".2f") if previous else None
        else:
            status = "new"
            changes.append(line)
            totals[ref] += Decimal(line["line_total"])
        line["classification"] = status
        if units or previous:
            days[ref] = max(days.get(ref, 0), ("duplicate", "new", "conflicting").index(status))
    for rank in days.values():
        counts[("duplicate", "new", "conflicting")[rank]] += 1
    if any(amount + (orders[ref].total_amount if ref in orders else 0) > MAX_AMOUNT for ref, amount in totals.items()):
        raise ValueError("M5 store-day total exceeds the supported monetary range.")
    return counts, changes, orders


def windows(rows, existing):
    ranges = {}
    for line in rows:
        key = line["source_line_id"]
        day = date.fromisoformat(line["order_date"][:10])
        first, last = ranges.get(key, (day, day))
        ranges[key] = min(day, first), max(day, last)
    for key, (first, last) in ranges.items():
        coverage = existing.get(key)
        if coverage and ((first - coverage.observed_through).days > 1 or
                         (coverage.observed_from - last).days > 1):
            raise ValueError(f"Missing days between saved and uploaded coverage for {key}.")
    return ranges


def lock_store_orders(db):
    if db.get_bind().dialect.name == "postgresql":
        # Coordinate with the baseline seed and simultaneous store/day uploads.
        db.execute(text("SELECT pg_advisory_xact_lock(116051620)"))


def commit(db, batch, rows, snapshot):
    info = batch.report["m5_data"]
    products, existing = resolve(db, info["config"]["store_id"], batch.mapping, lock=True)
    if any(products[row["source_line_id"]].id != row["product_id"] for row in rows):
        raise ValueError("M5 product mappings changed. Preview again.")
    ranges = windows(rows, existing)
    reviewed = [line["classification"] for line in rows]
    counts, changes, orders = compare(db, rows, info, existing, lock=True)
    if counts["conflicting"] or reviewed != [line["classification"] for line in rows]:
        raise ValueError("M5 history changed. Preview again before committing.")

    new_orders, lines = {}, []
    total = Decimal("0.00")
    for line in changes:
        if not line["quantity"]:
            continue
        ref = line["invoice_no"]
        if ref not in orders:
            stamp = datetime.fromisoformat(line["order_date"])
            orders[ref] = new_orders[ref] = SalesOrder(external_reference=ref, order_date=stamp,
                created_at=stamp, sales_channel="OFFLINE", total_amount=Decimal(0))
            db.add(orders[ref])
        amount = Decimal(line["line_total"])
        orders[ref].total_amount += amount
        total += amount
        lines.append(SalesItem(order=orders[ref], product_id=line["product_id"], quantity=line["quantity"],
                               unit_price=Decimal(line["unit_price"]), line_total=amount))
    db.add_all(lines)
    db.flush()
    for ref, order in new_orders.items():
        db.add(ImportInvoice(source_system="m5", invoice_no=ref, sales_order_id=order.id,
            batch_id=batch.id, fingerprint=sha256((ref + batch.file_sha256).encode()).hexdigest()))
    revisions = []
    for key in sorted({line["source_line_id"] for line in changes}):
        product = products[key]
        coverage = existing.get(key)
        previous = snapshot(coverage) if coverage else None
        first, last = ranges[key]
        if not coverage:
            coverage = ForecastCoverage(product_id=product.id, source="m5",
                configuration={**info["config"], **info["metadata"][key], "upload_origin": batch.id},
                observed_from=first, observed_through=last)
            db.add(coverage)
        coverage.observed_from = min(first, coverage.observed_from)
        coverage.observed_through = max(last, coverage.observed_through)
        cfg = coverage.configuration
        coverage.configuration = {**cfg, "observed_through": coverage.observed_through.isoformat(),
            "sales_import_batch_ids": [*cfg.get("sales_import_batch_ids", []), batch.id],
            "latest_upload_version": info["version"]}
        coverage.dataset_version = f"import:{batch.id}"
        revisions.append({"product_id": product.id, "previous": previous, "current": snapshot(coverage)})
    return {"imported_invoices": len(new_orders), "duplicate_invoices": counts["duplicate"],
            "imported_items": len(lines), "imported_total": format(total, ".2f"), "coverage_changes": revisions}
