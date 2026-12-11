from datetime import date
from sqlalchemy import select
from sqlalchemy.orm import Session
from models.purchasing import PurchaseOrder


def incoming_orders(db: Session, product_id: int) -> list[dict]:
    rows = db.scalars(select(PurchaseOrder).where(
        PurchaseOrder.product_id == product_id,
        PurchaseOrder.status.in_(("ordered", "partially_received")),
    ).order_by(PurchaseOrder.id))
    return [{"purchase_order_id": row.id, "quantity": row.quantity - row.received_quantity,
             "expected_on": row.expected_on.isoformat()} for row in rows]


def weekly_receipts(orders: list[dict], review_date: date) -> list[dict]:
    # Weekly model: dates fall into weekly buckets; overdue receipts are assumed in week 1.
    return [{"arrival_week": max(1, (date.fromisoformat(order["expected_on"]) - review_date).days // 7 + 1),
             "quantity": order["quantity"]} for order in orders]
