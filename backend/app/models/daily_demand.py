from datetime import date

from sqlalchemy import CheckConstraint, Date, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base


class DailyDemand(Base):
    """Observed unit sales, not customer invoices or physical inventory movements."""

    __tablename__ = "daily_demand"
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    quantity: Mapped[int] = mapped_column()
    __table_args__ = (CheckConstraint("quantity >= 0", name="ck_daily_demand_quantity"),)
