from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.dependencies import get_db
from models.replenishment import ReplenishmentPolicy
from schemas.batch_report import BatchReportBatch, BatchReportOption
from schemas.inventory_exceptions import ExceptionClassification, ExceptionMode, InventoryExceptionPage, ReviewStatus
from schemas.replenishment import DecisionRequest, PolicyRequest, RecommendationRequest, ReplenishmentForecastResponse
from services.batch_report import list_report_batches, load_batch_report
from services.forecast_engine import resolve_run
from services.inventory_exceptions import list_exceptions
from services.m5_stock import saved_m5_stock
from services.replenishment import (
    generate_recommendation, get_recommendation, get_weekly_forecast, list_recommendations,
    policy_dict, put_policy, review_recommendation,
    recommendation_inbox,
)
from utils.security.bearer import require_admin


router = APIRouter(prefix="/decisions", tags=["Decision Support"])


def require_manager(current_user: dict = Depends(require_admin)):
    return int(current_user["sub"])


def execute(db, fn, *args):
    try:
        return fn(db, *args)
    except (ValueError, IntegrityError) as error:
        db.rollback()
        message = str(error) if isinstance(error, ValueError) else "Conflicting request; reload and retry"
        raise HTTPException(status_code=409, detail=message)


@router.put("/policies/{product_id}")
def update_policy(
    product_id: int,
    payload: PolicyRequest,
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return execute(db, put_policy, product_id, payload.model_dump())


@router.get("/policies")
def policies(user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    return [policy_dict(row) for row in db.scalars(select(ReplenishmentPolicy).order_by(ReplenishmentPolicy.product_id))]


@router.post("/generate")
def generate(
    payload: RecommendationRequest,
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return execute(db, generate_recommendation, payload.model_dump(), user_id)


@router.get("/m5-stock/{product_id}")
def m5_stock(product_id: int, user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    try:
        return {"quantity_on_hand": saved_m5_stock(db, product_id)}
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/weekly-forecast", response_model=ReplenishmentForecastResponse)
def weekly_forecast(
    product_id: int = Query(ge=1),
    run_id: str | None = Query(default=None, min_length=1, max_length=36),
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    try:
        return get_weekly_forecast(db, product_id, run_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/exceptions", response_model=InventoryExceptionPage)
def exceptions(
    run_id: str = Query(min_length=1, max_length=36),
    mode: ExceptionMode = Query(default="simulation"),
    classification: ExceptionClassification | None = Query(default=None),
    review_status: ReviewStatus | None = Query(default=None),
    sort_by: Literal["product", "classification", "shortage", "quantity", "status"] | None = None,
    sort_direction: Literal["asc", "desc"] = "asc",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    if not run_id.strip():
        raise HTTPException(status_code=422, detail="Enter a forecast run ID")
    try:
        run = resolve_run(db, run_id.strip())
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return list_exceptions(db, run, mode, limit, offset, classification, review_status, sort_by, sort_direction)


@router.get("/recommendations")
def recommendations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    sort_by: Literal["product", "sku", "date", "quantity", "status"] | None = None,
    sort_direction: Literal["asc", "desc"] = "asc",
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return list_recommendations(db, limit, offset, sort_by, sort_direction)


@router.get("/recommendations/{recommendation_id}")
def recommendation(
    recommendation_id: int,
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    result = get_recommendation(db, recommendation_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Recommendation not found")
    return result


@router.get("/inbox")
def inbox(
    mode: ExceptionMode | None = Query(default=None),
    run_id: str | None = Query(default=None, min_length=1, max_length=36),
    sort_product: Literal["asc", "desc"] | None = Query(default=None),
    sort_by: Literal["product", "priority", "quantity", "status"] | None = None,
    sort_direction: Literal["asc", "desc"] = "asc",
    status: ReviewStatus | None = Query(default=None),
    search: str = Query(default="", max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return recommendation_inbox(db, mode, status, search, limit, offset, run_id, sort_product, sort_by, sort_direction)


def report_dates(from_date: date | None = None, to_date: date | None = None):
    if (from_date is None) != (to_date is None):
        raise HTTPException(status_code=422, detail="Enter both review dates")
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status_code=422, detail="Choose an end date on or after the start date")
    return from_date, to_date


@router.get("/batch-report/batches", response_model=list[BatchReportOption])
def report_batches(
    dates: tuple[date | None, date | None] = Depends(report_dates),
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return list_report_batches(db, *dates)


@router.get("/batch-report", response_model=list[BatchReportBatch])
def batch_report(
    run_id: str | None = Query(default=None, min_length=1, max_length=36),
    dates: tuple[date | None, date | None] = Depends(report_dates),
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    if (run_id is None) == (dates[0] is None) or (run_id is not None and not run_id.strip()):
        raise HTTPException(status_code=422, detail="Choose one forecast batch or a review date range")
    return load_batch_report(db, run_id.strip() if run_id is not None else None, *dates)


@router.patch("/recommendations/{recommendation_id}")
def review(
    recommendation_id: int,
    payload: DecisionRequest,
    user_id: int = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return execute(db, review_recommendation, recommendation_id, payload.model_dump(), user_id)
