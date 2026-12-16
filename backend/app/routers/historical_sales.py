from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database.dependencies import get_db
from schemas.historical_sales import HistoricalProduct, HistoricalSalesPage
from services.historical_sales import historical_products, historical_sales
from utils.security.bearer import require_auth

router = APIRouter(prefix="/historical-sales", tags=["Historical Sales"])


@router.get("/products", response_model=list[HistoricalProduct])
def products(current_user: dict = Depends(require_auth), db: Session = Depends(get_db)):
    return historical_products(db)


@router.get("", response_model=HistoricalSalesPage)
def sales(product_id: int | None = Query(default=None, ge=1), date_from: date | None = None,
          date_to: date | None = None, granularity: Literal["daily", "weekly", "monthly"] = "daily",
          limit: int = Query(default=25, ge=1, le=200), offset: int = Query(default=0, ge=0),
          sort_by: Literal["period", "product", "quantity", "observed_days", "coverage"] | None = None,
          sort_direction: Literal["asc", "desc"] = "asc",
          current_user: dict = Depends(require_auth), db: Session = Depends(get_db)):
    try:
        return historical_sales(db, product_id, date_from, date_to, granularity, limit, offset, sort_by, sort_direction)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
