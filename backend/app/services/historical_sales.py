"""Read reported M5 unit sales without creating orders or inventory movements."""
from calendar import monthrange
from datetime import date, timedelta

from sqlalchemy import Date, Integer, cast, extract, func, select, text
from sqlalchemy.orm import Session

from models.forecast_evidence import ForecastCoverage
from models.product import Product
from models.sales_item import SalesItem
from models.sales_order import M5_ORDER_PREFIX, SalesOrder
from utils.table_sort import sort_column


def historical_products(db: Session) -> list[dict]:
    source = observations(db)
    daily = source.c
    rows = db.execute(select(Product, ForecastCoverage, func.min(daily.day), func.max(daily.day), func.count())
        .join(ForecastCoverage, ForecastCoverage.product_id == Product.id)
        .join(source, daily.product_id == Product.id)
        .group_by(Product.id, ForecastCoverage.product_id).order_by(Product.name, Product.id))
    return [{"product_id": product.id, "product_name": product.name, "product_sku": product.sku,
             "store_id": coverage.configuration.get("store_id"), "item_id": coverage.configuration.get("item_id"),
             "dataset_version": coverage.dataset_version, "observed_from": first,
             "observed_through": last, "daily_records": count}
            for product, coverage, first, last, count in rows]



def observations(db):
    store = ForecastCoverage.configuration["history_store"].as_string()
    calendar = select(ForecastCoverage.product_id, ForecastCoverage.observed_from.label("day"),
                      ForecastCoverage.observed_through.label("last_day")).where(
        ForecastCoverage.source == "m5", store == "sales_items").cte("m5_calendar", recursive=True)
    sqlite = db.get_bind().dialect.name == "sqlite"
    following = func.date(calendar.c.day, "+1 day") if sqlite else calendar.c.day + 1
    calendar = calendar.union_all(select(calendar.c.product_id, following, calendar.c.last_day)
                                  .where(calendar.c.day < calendar.c.last_day))
    day = func.date(SalesOrder.order_date if sqlite else func.timezone("UTC", SalesOrder.order_date))
    sales = select(SalesItem.product_id, day.label("day"), func.sum(SalesItem.quantity).label("quantity")).join(
        SalesOrder, SalesOrder.id == SalesItem.sales_order_id).where(SalesOrder.external_reference.startswith(M5_ORDER_PREFIX)).group_by(
        SalesItem.product_id, day).subquery()
    return select(calendar.c.product_id, calendar.c.day, func.coalesce(sales.c.quantity, 0).label("quantity")
        ).outerjoin(sales, (calendar.c.product_id == sales.c.product_id) & (calendar.c.day == sales.c.day)).subquery()


def historical_sales(db: Session, product_id: int | None, date_from: date | None,
                     date_to: date | None, granularity: str, limit: int, offset: int,
                     sort_by: str | None = None, sort_direction: str = "asc") -> dict:
    if date_from and date_to and date_from > date_to:
        raise ValueError("date_from must be on or before date_to")
    if product_id is not None and not db.scalar(select(ForecastCoverage.product_id).where(
            ForecastCoverage.product_id == product_id, ForecastCoverage.source == "m5")):
        raise LookupError("M5 product not found")
    daily = observations(db).c
    conditions = []
    if product_id is not None:
        conditions.append(daily.product_id == product_id)
    if date_from:
        conditions.append(daily.day >= date_from)
    if date_to:
        conditions.append(daily.day <= date_to)
    source = select(daily.product_id, daily.day, daily.quantity, Product.name.label("product_name"),
                    Product.sku.label("product_sku")).join(Product, Product.id == daily.product_id).where(*conditions).subquery()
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
    query = select(grouped)
    if sort_by == "coverage":
        if granularity == "monthly":
            if db.get_bind().dialect.name == "sqlite":
                month_end = func.date(grouped.c.period_start, "+1 month", "-1 day")
                days = cast(func.strftime("%d", month_end), Integer)
            else:
                days = extract("day", grouped.c.period_start + text("INTERVAL '1 month - 1 day'"))
        else:
            days = 7 if granularity == "weekly" else 1
        query = query.order_by(sort_column(grouped.c.observed_days < days, sort_direction))
    elif sort_by:
        columns = {
            "period": grouped.c.period_start,
            "product": func.lower(grouped.c.product_name),
            "quantity": grouped.c.quantity,
            "observed_days": grouped.c.observed_days,
        }
        query = query.order_by(sort_column(columns[sort_by], sort_direction))
    rows = db.execute(query.order_by(grouped.c.period_start.desc(), grouped.c.product_id)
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
