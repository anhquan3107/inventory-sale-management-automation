from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database.dependencies import get_db
from utils.security.bearer import require_auth
from schemas.dashboard import (
    CurrentStockResponse,
    DashboardSummaryResponse,
    RevenueTrendItem,
    TopProductItem,
    LowStockItem,
    RecentSaleItem,
)
from services.dashboard import (
    get_dashboard_summary,
    get_revenue_trend,
    get_top_products,
    LOW_STOCK_THRESHOLD,
    stock_products,
    get_recent_sales,
)

from services.dashboard_trends import weekly_m5_trend

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    summary="Dashboard KPI summary",
)
def dashboard_summary(
    current_user: dict = Depends(require_auth),
    db: Session = Depends(get_db),
):
    return get_dashboard_summary(db)


@router.get(
    "/revenue-trend",
    response_model=list[RevenueTrendItem],
    summary="Revenue trend for line chart",
)
def revenue_trend(
    days: int = Query(default=7, ge=1, le=90),
    current_user: dict = Depends(require_auth),
    db: Session = Depends(get_db),
):
    return get_revenue_trend(db, days=days)


@router.get(
    "/top-products",
    response_model=list[TopProductItem],
    summary="Top selling products for bar chart",
)
def top_products(
    limit: int = Query(default=5, ge=1, le=20),
    current_user: dict = Depends(require_auth),
    db: Session = Depends(get_db),
):
    return get_top_products(db, limit=limit)


@router.get(
    "/low-stock",
    response_model=list[LowStockItem],
    summary="Low stock alert items",
)
def low_stock(
    current_user: dict = Depends(require_auth),
    db: Session = Depends(get_db),
):
    return stock_products(db, low_only=True)


@router.get("/current-stock", response_model=CurrentStockResponse)
def current_stock(
    current_user: dict = Depends(require_auth),
    db: Session = Depends(get_db),
):
    return {"low_stock_threshold": LOW_STOCK_THRESHOLD, "items": stock_products(db)}


@router.get(
    "/recent-sales",
    response_model=list[RecentSaleItem],
    summary="Recent sales activity",
)
def recent_sales(
    limit: int = Query(default=5, ge=1, le=50),
    current_user: dict = Depends(require_auth),
    db: Session = Depends(get_db),
):
    return get_recent_sales(db, limit=limit)

def weekly_date_range(date_from: date | None = None, date_to: date | None = None) -> tuple[date | None, date | None]:
    if (date_from is None) != (date_to is None):
        raise HTTPException(422, "Provide both a start date and an end date.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Start date must be on or before the end date.")
    return date_from, date_to


@router.get("/m5-weekly-trend")
def m5_weekly_trend(
    product_id: int | None = Query(default=None, gt=0),
    run_id: str | None = Query(default=None, max_length=36),
    date_range: tuple[date | None, date | None] = Depends(weekly_date_range),
    current_user: dict = Depends(require_auth),
    db: Session = Depends(get_db),
):
    return weekly_m5_trend(db, product_id, run_id, *date_range)


@router.get("/weekly-sales")
def weekly_sales(
    product_id: int | None = Query(default=None, gt=0),
    run_id: str | None = Query(default=None, max_length=36),
    group_by: Literal["daily", "weekly"] = "weekly",
    date_range: tuple[date | None, date | None] = Depends(weekly_date_range),
    current_user: dict = Depends(require_auth),
    db: Session = Depends(get_db),
):
    return weekly_m5_trend(db, product_id, run_id, *date_range, include_recorded=True, daily=group_by == "daily")
