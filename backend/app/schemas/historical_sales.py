from datetime import date
from typing import Literal

from pydantic import BaseModel


class HistoricalProduct(BaseModel):
    product_id: int
    product_name: str
    product_sku: str
    store_id: str | None
    item_id: str | None
    dataset_version: str
    observed_from: date
    observed_through: date
    daily_records: int


class HistoricalSummary(BaseModel):
    total_units: int
    daily_records: int
    products: int
    calendar_days: int
    observed_from: date | None
    observed_through: date | None


class HistoricalSalesRow(BaseModel):
    product_id: int
    product_name: str
    product_sku: str
    period_start: date
    period_end: date
    quantity: int
    observed_days: int
    observed_from: date
    observed_through: date
    is_partial: bool


class HistoricalSalesPage(BaseModel):
    source: Literal["m5"]
    granularity: Literal["daily", "weekly", "monthly"]
    date_from: date | None
    date_to: date | None
    summary: HistoricalSummary
    total: int
    limit: int
    offset: int
    items: list[HistoricalSalesRow]
