from datetime import date, timedelta

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from models.forecast_accuracy import ForecastAccuracy
from models.forecast_evidence import ForecastCoverage
from models.forecast_prediction import ForecastPrediction
from models.forecast_run import ForecastRun
from models.product import Product
from models.purchasing import PurchaseOrder
from models.replenishment import InventoryRecommendation
from models.sales_item import SalesItem
from models.sales_order import M5_ORDER_PREFIX, SalesOrder
from services.forecast_data_prep import period_start
from services.forecast_intervals import pooled_validation_rmse, prediction_bounds


def weekly_m5_trend(db: Session, product_id: int | None, run_id: str | None) -> dict:
    products = db.execute(select(Product.id, Product.name, ForecastCoverage.observed_from,
                                 ForecastCoverage.observed_through).join(
        ForecastCoverage, ForecastCoverage.product_id == Product.id).where(
        ForecastCoverage.source == "m5", ForecastCoverage.configuration["history_store"].as_string() == "sales_items"
    ).order_by(Product.name, Product.id)).all()
    selected = [row for row in products if product_id is None or row.id == product_id]
    result = {"products": [{"id": row.id, "name": row.name} for row in products], "runs": [], "weeks": [],
              "outstanding_units": db.scalar(select(func.coalesce(func.sum(
                  PurchaseOrder.quantity - PurchaseOrder.received_quantity), 0)).where(
                      PurchaseOrder.status.in_(("ordered", "partially_received"))))}
    if not selected:
        return result

    last_day = min(row.observed_through for row in selected)
    last_week = period_start(last_day + timedelta(days=1), "weekly") - timedelta(weeks=1)
    first_day = max(row.observed_from for row in selected)
    first_week = max(period_start(first_day + timedelta(days=6), "weekly"), last_week - timedelta(weeks=11))
    actual = {first_week + timedelta(weeks=step): 0 for step in range((last_week - first_week).days // 7 + 1)}
    stamp = SalesOrder.order_date
    if db.get_bind().dialect.name == "postgresql":
        stamp = func.timezone("UTC", stamp)
    day = func.date(stamp)
    rows = db.execute(select(day, func.sum(SalesItem.quantity)).join(SalesOrder).where(
        SalesOrder.external_reference.startswith(M5_ORDER_PREFIX),
        SalesItem.product_id.in_([row.id for row in selected]),
        day >= first_week.isoformat(), day < (last_week + timedelta(weeks=1)).isoformat(),
    ).group_by(day))
    for value, units in rows:
        parsed = date.fromisoformat(value) if isinstance(value, str) else value
        actual[period_start(parsed, "weekly")] += units

    forecast = {}
    if product_id is not None:
        weekly = select(ForecastPrediction).where(ForecastPrediction.product_id == product_id,
                                                  ForecastPrediction.granularity == "weekly")
        recommendation = InventoryRecommendation
        has_recommendations = select(recommendation.id).where(
            recommendation.run_ref_id == ForecastRun.id,
            recommendation.product_id == product_id,
            recommendation.snapshot["archived"].as_boolean().is_not(True),
        ).exists().label("has_recommendations")
        runs = db.execute(select(ForecastRun.run_id, ForecastRun.as_of_date, has_recommendations).where(
            ForecastRun.as_of_date.is_not(None),
            weekly.where(ForecastPrediction.run_ref_id == ForecastRun.id).exists()
        ).order_by(ForecastRun.as_of_date.desc(), ForecastRun.id.desc())).all()
        result["runs"] = [{"id": row.run_id, "date": row.as_of_date, "has_recommendations": row.has_recommendations}
                          for row in runs]
        if run_id:
            predictions = db.execute(weekly.add_columns(ForecastAccuracy.details)
                .join(ForecastRun, ForecastRun.id == ForecastPrediction.run_ref_id)
                .outerjoin(ForecastAccuracy, and_(
                    ForecastAccuracy.run_ref_id == ForecastPrediction.run_ref_id,
                    ForecastAccuracy.product_id == ForecastPrediction.product_id,
                    ForecastAccuracy.granularity == ForecastPrediction.granularity,
                    ForecastAccuracy.selected_model == ForecastPrediction.selected_model,
                ))
                .where(ForecastRun.run_id == run_id))
            for row, details in predictions:
                lower, upper = row.confidence_lower, row.confidence_upper
                if lower is None or upper is None:
                    # Saved runs have validation metrics even when bounds were omitted.
                    rmse = pooled_validation_rmse(details or {}, row.selected_model)
                    lower, upper = prediction_bounds(row.predicted_quantity, rmse)
                forecast[row.period_start] = {
                    "forecast": float(row.predicted_quantity),
                    "forecast_lower": float(lower) if lower is not None else None,
                    "forecast_upper": float(upper) if upper is not None else None,
                }
    empty_forecast = {"forecast": None, "forecast_lower": None, "forecast_upper": None}
    result["weeks"] = [{"week": week, "actual": actual.get(week), **forecast.get(week, empty_forecast)}
                       for week in sorted(actual.keys() | forecast.keys())]
    return result
