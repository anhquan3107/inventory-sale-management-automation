"""Read reported M5 unit sales without creating orders or inventory movements."""
from calendar import monthrange
from datetime import date, timedelta

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from models.daily_demand import DailyDemand
from models.forecast_evidence import ForecastCoverage
from models.product import Product


def historical_products(db: Session) -> list[dict]:
    rows = db.execute(select(Product, ForecastCoverage, func.min(DailyDemand.day),
                             func.max(DailyDemand.day), func.count(DailyDemand.day))
        .join(ForecastCoverage, ForecastCoverage.product_id == Product.id)
        .join(DailyDemand, DailyDemand.product_id == Product.id)
        .where(ForecastCoverage.source == "m5")
        .group_by(Product.id, ForecastCoverage.product_id)
        .order_by(Product.name, Product.id)).all()
    return [{"product_id": product.id, "product_name": product.name, "product_sku": product.sku,
             "store_id": (coverage.configuration or {}).get("store_id"),
             "item_id": (coverage.configuration or {}).get("item_id"),
             "dataset_version": coverage.dataset_version, "observed_from": first,
             "observed_through": last, "daily_records": count}
            for product, coverage, first, last, count in rows]


def historical_sales(db: Session, product_id: int | None, date_from: date | None,
                     date_to: date | None, granularity: str, limit: int, offset: int) -> dict:
    if date_from and date_to and date_from > date_to:
        raise ValueError("date_from must be on or before date_to")
    if product_id is not None and not db.scalar(select(ForecastCoverage.product_id).where(
            ForecastCoverage.product_id == product_id, ForecastCoverage.source == "m5")):
        raise LookupError("M5 product not found")
    conditions = [ForecastCoverage.source == "m5"]
    if product_id is not None:
        conditions.append(DailyDemand.product_id == product_id)
    if date_from:
        conditions.append(DailyDemand.day >= date_from)
    if date_to:
        conditions.append(DailyDemand.day <= date_to)
    source = select(DailyDemand.product_id, DailyDemand.day, DailyDemand.quantity,
                    Product.name.label("product_name"), Product.sku.label("product_sku"))\
        .join(Product, Product.id == DailyDemand.product_id)\
        .join(ForecastCoverage, ForecastCoverage.product_id == DailyDemand.product_id)\
        .where(*conditions).subquery()
    summary = db.execute(select(func.coalesce(func.sum(source.c.quantity), 0).label("total_units"),
        func.count().label("daily_records"), func.count(func.distinct(source.c.product_id)).label("products"),
        func.count(func.distinct(source.c.day)).label("calendar_days"),
        func.min(source.c.day).label("observed_from"), func.max(source.c.day).label("observed_through"))).mappings().one()
    bucket = source.c.day
    if granularity != "daily":
        if db.get_bind().dialect.name == "sqlite":
            bucket = func.date(source.c.day, "-6 days", "weekday 1") if granularity == "weekly" else func.date(source.c.day, "start of month")
        else:
            bucket = cast(func.date_trunc("week" if granularity == "weekly" else "month", source.c.day), Date)
    grouped = select(source.c.product_id, source.c.product_name, source.c.product_sku,
        bucket.label("period_start"), func.sum(source.c.quantity).label("quantity"),
        func.count().label("observed_days"), func.min(source.c.day).label("observed_from"),
        func.max(source.c.day).label("observed_through"))\
        .group_by(source.c.product_id, source.c.product_name, source.c.product_sku, bucket).subquery()
    total = db.scalar(select(func.count()).select_from(grouped))
    rows = db.execute(select(grouped).order_by(grouped.c.period_start.desc(), grouped.c.product_id)
                      .limit(limit).offset(offset)).mappings()
    items = []
    for row in rows:
        item = dict(row)
        start = item["period_start"]
        if isinstance(start, str):
            start = date.fromisoformat(start)
        days = 7 if granularity == "weekly" else monthrange(start.year, start.month)[1] if granularity == "monthly" else 1
        items.append({**item, "period_start": start, "period_end": start + timedelta(days=days - 1),
                      "is_partial": item["observed_days"] < days})
    return {"source": "m5", "granularity": granularity, "date_from": date_from, "date_to": date_to,
            "summary": dict(summary), "total": total, "limit": limit, "offset": offset, "items": items}
