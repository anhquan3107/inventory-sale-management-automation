from datetime import date
from decimal import Decimal
from sqlalchemy import CheckConstraint, Date, ForeignKey, Numeric
from sqlalchemy.orm import Mapped, mapped_column
from database.base import Base


class M5Price(Base):
    """Reported selling prices by native retailer week, not supplier costs."""
    __tablename__ = "m5_prices"
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), primary_key=True)
    wm_yr_wk: Mapped[int] = mapped_column(primary_key=True)
    week_start: Mapped[date] = mapped_column(Date)
    week_end: Mapped[date] = mapped_column(Date)
    sell_price: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    __table_args__ = (
        CheckConstraint("sell_price > 0", name="ck_m5_price_positive"),
        CheckConstraint("week_end >= week_start", name="ck_m5_price_dates"),
    )
