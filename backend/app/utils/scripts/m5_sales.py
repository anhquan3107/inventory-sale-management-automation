"""Load M5 daily store totals into the same sales tables as the demo seed."""
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from models.forecast_evidence import ForecastCoverage
from models.product import Product
from models.sales_item import SalesItem
from models.sales_order import M5_ORDER_PREFIX, SalesOrder


def sales_configuration(dataset):
    return {**dataset["configuration"], "history_store": "sales_items",
            "price_history": "sales_items.unit_price",
            "sales_channel": "OFFLINE (assumed in-store sales)",
            "order_grain": "one summary per store and sales day",
            "inventory": "historical sales import does not change stock"}


def import_sales(db, dataset):
    config = sales_configuration(dataset)
    store = config["store_id"]
    prefix = f"{M5_ORDER_PREFIX}{store}/"
    days = defaultdict(list)
    ids = []
    created = 0
    try:
        coverages = db.scalars(select(ForecastCoverage).where(ForecastCoverage.source == "m5")).all()
        by_item = {}
        for coverage in coverages:
            metadata = coverage.configuration
            if metadata.get("store_id") == store:
                key = metadata["item_id"]
                if key in by_item or metadata.get("files") != config["files"]:
                    raise ValueError(f"Conflicting M5 source for {store}/{key}")
                by_item[key] = coverage
        for item in dataset["items"]:
            key = item["item_id"]
            records = dataset["prices"][key]
            prices = {r["week_start"]: r["sell_price"] for r in records}
            metadata = {**config, "item_id": key, "dept_id": item["department"], "cat_id": item["category"],
                        "state_id": item["state"], "checksum": dataset["checksum"]}
            coverage = by_item.get(key)
            if coverage:
                pid = coverage.product_id
                if coverage.observed_from != item["observed_from"] or coverage.observed_through != dataset["observed_through"]:
                    raise ValueError(f"Coverage conflict for {key}")
                coverage.configuration = metadata
            else:
                completed = [r for r in records if r["week_end"] <= dataset["observed_through"]]
                sku = f"M5-{dataset['checksum'][:12]}-{store}-{key}"
                product = Product(sku=sku, name=f"M5 {key} ({store})", category=item["category"],
                                  unit_price=completed[-1]["sell_price"] if completed else Decimal(0), is_active=True)
                db.add(product)
                db.flush()
                pid = product.id
                db.add(ForecastCoverage(product_id=pid, observed_from=item["observed_from"],
                        observed_through=dataset["observed_through"], dataset_version=dataset["version"],
                        source="m5", configuration=metadata))
            ids.append(pid)
            for index, quantity in enumerate(item["quantities"]):
                if quantity:
                    day = item["observed_from"] + timedelta(days=index)
                    price = prices[day - timedelta(days=(day.weekday() - 5) % 7)]
                    if price != price.quantize(Decimal(".01")):
                        raise ValueError(f"Price exceeds sales table precision for {key} on {day}")
                    days[day].append((pid, quantity, price))
        orders = {order.external_reference: order for order in db.scalars(select(SalesOrder)
                  .where(SalesOrder.external_reference.startswith(prefix, autoescape=True))
                  .options(selectinload(SalesOrder.items)))}
        for day, lines in sorted(days.items()):
            ref = prefix + day.isoformat()
            order = orders.get(ref)
            if order is None:
                stamp = datetime.combine(day, time(12), timezone.utc)
                order = SalesOrder(order_date=stamp, created_at=stamp, sales_channel="OFFLINE", external_reference=ref,
                                   total_amount=Decimal(0))
                db.add(order)
                created += 1
            saved = {line.product_id: line for line in order.items}
            for pid, quantity, price in lines:
                amount = quantity * price
                if pid in saved:
                    line = saved[pid]
                    if (line.quantity, line.unit_price, line.line_total) != (quantity, price, amount):
                        raise ValueError(f"Existing sales differ for {ref}, product {pid}")
                else:
                    order.items.append(SalesItem(product_id=pid, quantity=quantity, unit_price=price, line_total=amount))
                    order.total_amount += amount
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"dataset_version": dataset["version"], "checksum": dataset["checksum"], "store_id": store,
            "product_ids": ids, "sales_days": len(days), "orders_created": created,
            "units": sum(qty for lines in days.values() for _, qty, _ in lines)}
