from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func, select
from typing import Sequence
from datetime import datetime

from models.sales_order import SalesOrder
from models.sales_item import SalesItem
from utils.table_sort import sort_column


def sales_query(
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sales_channel: str | None = None,
    product_id: int | None = None,
):
    stmt = select(SalesOrder)

    if date_from:
        stmt = stmt.where(SalesOrder.order_date >= date_from)

    if date_to:
        stmt = stmt.where(SalesOrder.order_date <= date_to)

    if sales_channel:
        stmt = stmt.where(SalesOrder.sales_channel == sales_channel)

    if product_id:
        stmt = stmt.where(SalesOrder.items.any(SalesItem.product_id == product_id))
    return stmt


def list_sales(
    db: Session,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sales_channel: str | None = None,
    product_id: int | None = None,
) -> Sequence[SalesOrder]:
    stmt = sales_query(date_from, date_to, sales_channel, product_id)
    return db.scalars(stmt.order_by(SalesOrder.order_date.desc(), SalesOrder.id.desc())).all()


def list_sales_page(
    db: Session, *, date_from: datetime | None, date_to: datetime | None,
    sales_channel: str | None, product_id: int | None, sort: str, limit: int, offset: int,
    sort_by: str | None = None, sort_direction: str = "asc",
) -> dict:
    stmt = sales_query(date_from, date_to, sales_channel, product_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    if sort_by:
        columns = {
            "id": SalesOrder.id,
            "date": SalesOrder.order_date,
            "channel": func.lower(SalesOrder.sales_channel),
            "amount": SalesOrder.total_amount,
        }
        stmt = stmt.order_by(sort_column(columns[sort_by], sort_direction))
    elif sort == "date":
        stmt = stmt.order_by(SalesOrder.order_date.desc())
    items = db.scalars(stmt.order_by(SalesOrder.id.desc()).limit(limit).offset(offset)).all()
    return {"items": items, "total": total}


def get_sale_detail(
    db: Session,
    order_id: int
) -> SalesOrder | None:
    stmt = (
        select(SalesOrder)
        .where(SalesOrder.id == order_id)
        .options(joinedload(SalesOrder.items))
    )

    return db.execute(stmt).scalars().first()
