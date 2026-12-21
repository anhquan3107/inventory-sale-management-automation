from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import and_, func, or_, select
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


def outstanding_units(db: Session) -> int:
    return db.scalar(select(func.coalesce(func.sum(
        PurchaseOrder.quantity - PurchaseOrder.received_quantity), 0)).where(
            PurchaseOrder.status.in_(("ordered", "partially_received"))))


def recorded_sale_filter():
    reference = SalesOrder.external_reference
    return or_(reference.is_(None), ~reference.startswith(M5_ORDER_PREFIX))


def latest_recorded_week(db: Session) -> date | None:
    latest = db.scalar(select(func.max(SalesOrder.order_date)).where(
        recorded_sale_filter(), SalesOrder.order_date <= datetime.now(timezone.utc),
    ))
    if latest is None:
        return None
    if latest.tzinfo is not None:
        latest = latest.astimezone(timezone.utc)
    return period_start(latest.date(), "weekly")


def recorded_sales_by_period(
    db: Session, product_id: int | None, first_day: date, last_day: date, *, daily: bool,
) -> dict[date, int]:
    today = datetime.now(timezone.utc).date()
    last_day = min(last_day, today)
    if first_day > last_day:
        return {}

    stamp = SalesOrder.order_date
    day = func.date(func.timezone("UTC", stamp) if db.get_bind().dialect.name == "postgresql" else stamp)
    sales = select(day, func.sum(SalesItem.quantity)).join(SalesOrder).where(
        recorded_sale_filter(),
        stamp >= datetime.combine(first_day, time.min, timezone.utc),
        stamp < datetime.combine(last_day + timedelta(days=1), time.min, timezone.utc),
    ).group_by(day)
    if product_id is not None:
        sales = sales.where(SalesItem.product_id == product_id)
    actual: dict[date, int] = {}
    for value, units in db.execute(sales):
        parsed = date.fromisoformat(value) if isinstance(value, str) else value
        point = parsed if daily else period_start(parsed, "weekly")
        actual[point] = actual.get(point, 0) + units
    if daily:
        for week in {period_start(day, "weekly") for day in actual}:
            for offset in range(7):
                day = week + timedelta(days=offset)
                if first_day <= day <= last_day:
                    actual.setdefault(day, 0)
    return actual


def weekly_m5_trend(
    db: Session, product_id: int | None, run_id: str | None,
    date_from: date | None = None, date_to: date | None = None,
    *, include_recorded: bool = False, daily: bool = False,
) -> dict:
    products = db.execute(select(Product.id, Product.name, ForecastCoverage.observed_from,
                                 ForecastCoverage.observed_through).join(
        ForecastCoverage, ForecastCoverage.product_id == Product.id).where(
        ForecastCoverage.source == "m5", ForecastCoverage.configuration["history_store"].as_string() == "sales_items"
    ).order_by(Product.name, Product.id)).all()
    selected = [row for row in products if product_id is None or row.id == product_id]
    chart_products = db.execute(select(Product.id, Product.name).order_by(Product.name, Product.id)) if include_recorded else products
    result = {"products": [{"id": row.id, "name": row.name} for row in chart_products], "runs": [], "weeks": [],
              "outstanding_units": outstanding_units(db)}
    if not selected and not include_recorded:
        return result

    from_week = period_start(date_from, "weekly") if date_from else None
    to_week = period_start(date_to, "weekly") if date_to else None
    coverage = selected or products
    m5_last_week = (period_start(min(row.observed_through for row in coverage) + timedelta(days=1), "weekly")
                    - timedelta(weeks=1)) if coverage else period_start(datetime.now(timezone.utc).date(), "weekly")
    recorded_default = latest_recorded_week(db) if include_recorded and from_week is None and to_week is None else None
    default_end = max(m5_last_week, recorded_default) if recorded_default else m5_last_week
    first_week = from_week if from_week is not None else default_end - timedelta(weeks=11)
    last_week = to_week if to_week is not None else default_end
    first_day = date_from if daily and date_from else first_week
    last_day = date_to if daily and date_to else last_week + timedelta(days=min(6, (date.max - last_week).days))
    actual = {}
    if selected:
        observed_from = max(row.observed_from for row in selected)
        observed_through = min(row.observed_through for row in selected)
        m5_start = max(first_day, observed_from if daily else period_start(observed_from + timedelta(days=6), "weekly"))
        m5_end = min(last_day, observed_through if daily else m5_last_week + timedelta(days=6))
        period_days = 1 if daily else 7
        actual = {m5_start + timedelta(days=step): 0 for step in range(0, (m5_end - m5_start).days + 1, period_days)}
        if actual:
            stamp = SalesOrder.order_date
            if db.get_bind().dialect.name == "postgresql":
                stamp = func.timezone("UTC", stamp)
            day = func.date(stamp)
            rows = db.execute(select(day, func.sum(SalesItem.quantity)).join(SalesOrder).where(
                SalesOrder.external_reference.startswith(M5_ORDER_PREFIX),
                SalesItem.product_id.in_([row.id for row in selected]),
                day >= m5_start.isoformat(), day <= m5_end.isoformat(),
            ).group_by(day))
            for value, units in rows:
                parsed = date.fromisoformat(value) if isinstance(value, str) else value
                actual[parsed if daily else period_start(parsed, "weekly")] += units
    recorded = recorded_sales_by_period(db, product_id, first_day, last_day, daily=daily) if include_recorded else {}

    forecast = {}
    if product_id is not None and not daily:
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
            predictions = weekly.add_columns(ForecastAccuracy.details)
            if from_week is not None or recorded_default is not None:
                predictions = predictions.where(ForecastPrediction.period_start >= first_week)
            if to_week is not None or recorded_default is not None:
                predictions = predictions.where(ForecastPrediction.period_start <= last_week)
            predictions = db.execute(predictions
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
    for week in sorted(actual.keys() | recorded.keys() | forecast.keys()):
        units = actual.get(week, 0) + recorded.get(week, 0) if week in actual or week in recorded else None
        point = {"week": week, "actual": units, **forecast.get(week, empty_forecast)}
        if include_recorded:
            point.update(m5_units=actual.get(week), recorded_units=recorded.get(week))
        result["weeks"].append(point)
    return result
