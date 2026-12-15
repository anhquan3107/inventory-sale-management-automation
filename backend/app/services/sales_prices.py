from datetime import date, timedelta

from sqlalchemy import func, select

from models.sales_item import SalesItem
from models.sales_order import M5_ORDER_PREFIX, SalesOrder


def m5_sales_prices(db, product_id, through):
    """Only weeks with a priced sale provide price evidence in the sales tables."""
    stamp = SalesOrder.order_date
    if db.get_bind().dialect.name == "postgresql":
        stamp = func.timezone("UTC", stamp)
    day = func.date(stamp)
    rows = db.execute(select(day, SalesItem.unit_price).join(SalesOrder).where(
        SalesItem.product_id == product_id, SalesOrder.external_reference.startswith(M5_ORDER_PREFIX), day <= through.isoformat()
    ).order_by(day))
    prices = {}
    for value, price in rows:
        sold = date.fromisoformat(value) if isinstance(value, str) else value
        start = sold - timedelta(days=(sold.weekday() - 5) % 7)
        prices[start] = {"week_start": start, "week_end": start + timedelta(days=6),
                         "sell_price": str(price), "wm_yr_wk": None}
    return list(prices.values())
