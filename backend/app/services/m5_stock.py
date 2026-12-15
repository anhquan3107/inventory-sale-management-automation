from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.enums.inventory_log_type import InventoryLogType
from models.forecast_evidence import ForecastCoverage
from models.inventory_log import InventoryLog


M5_STOCK_DATE = date(2016, 5, 16)


def is_m5_stock_product(db: Session, product_id: int) -> bool:
    coverage = db.get(ForecastCoverage, product_id)
    return bool(coverage and coverage.source == "m5"
                and coverage.configuration.get("store_id") == "CA_1")


def saved_m5_stock(db: Session, product_id: int) -> int:
    if not is_m5_stock_product(db, product_id):
        raise ValueError("This product has no saved M5 stock balance.")
    log = InventoryLog
    cutoff = datetime.combine(M5_STOCK_DATE + timedelta(days=1), time.min, timezone.utc)
    replay = select(log.id).where(log.product_id == product_id,
                                  log.log_type == InventoryLogType.M5_REPLAY.value,
                                  log.log_date < cutoff).correlate(None)
    stock = db.scalar(select(log.quantity_after).where(
        log.product_id == product_id, log.log_date < cutoff, replay.exists(),
        log.log_type.in_((InventoryLogType.INIT.value, InventoryLogType.M5_REPLAY.value,
                         InventoryLogType.RESTOCK.value)),
    ).order_by(log.log_date.desc(), log.id.desc()).limit(1))
    if stock is None:
        raise ValueError("No saved May 16 stock balance is available for this product.")
    return stock
