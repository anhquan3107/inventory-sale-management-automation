from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.forecast_accuracy import ForecastAccuracy
from models.forecast_prediction import ForecastPrediction
from models.forecast_run import ForecastRun
from models.replenishment import ReplenishmentPolicy
from services.safety_stock import safety_stock_estimate


SUPPORTED_FORECAST_VERSIONS = frozenset({"baseline-v2", "forecast-v3"})


def weekly_run_issue(run: ForecastRun) -> str | None:
    if run.as_of_date is None or (run.settings or {}).get("version") not in SUPPORTED_FORECAST_VERSIONS:
        return "Generate a supported evaluated forecast first; legacy or unknown runs cannot drive recommendations"
    if run.as_of_date.weekday() != 0:
        return "Weekly decisions require a Monday review date"
    return None


FORECAST_STATUS_GUIDANCE = {
    "unknown_coverage": "Declare the dates with complete sales records and generate a new forecast.",
    "coverage_ends_before_cutoff": "Extend sales coverage through the Sunday before the review, or use an earlier Monday.",
    "insufficient_history": "This forecast needs more complete weeks of sales history for the requested horizon.",
    "no_sales_signal": "The covered sales history has no recorded demand for this product.",
    "incomplete_daily_observations": "The daily demand import has missing observations; repair it before forecasting.",
    "mixed_history_sources": "Imported demand and transaction history cannot be mixed for the same product.",
}


def load_weekly_evidence(
    db: Session, run_id: int, product_id: int,
) -> tuple[ForecastAccuracy | None, list[ForecastPrediction]]:
    accuracy = db.scalar(select(ForecastAccuracy).where(
        ForecastAccuracy.run_ref_id == run_id,
        ForecastAccuracy.product_id == product_id,
        ForecastAccuracy.granularity == "weekly",
    ))
    predictions = list(db.scalars(select(ForecastPrediction).where(
        ForecastPrediction.run_ref_id == run_id,
        ForecastPrediction.product_id == product_id,
        ForecastPrediction.granularity == "weekly",
    ).order_by(ForecastPrediction.horizon_step)))
    return accuracy, predictions


def validate_forecast_periods(forecasts: list[ForecastPrediction], decision_date: date) -> None:
    for index, forecast in enumerate(forecasts):
        if forecast.horizon_step != index + 1 or forecast.period_start != decision_date + timedelta(weeks=index):
            raise ValueError("Forecast periods must start on the review date and contain consecutive weeks")


def forecast_eligibility_issue(
    run: ForecastRun,
    accuracy: ForecastAccuracy | None,
    predictions: list[ForecastPrediction],
    policy: ReplenishmentPolicy | None,
) -> str | None:
    if issue := weekly_run_issue(run):
        return issue
    if policy is None:
        return "Configure a replenishment policy first"
    if accuracy is None:
        return "This forecast run does not include the selected product"
    status = (accuracy.details or {}).get("status")
    if status != "evaluated":
        reason = "An evaluated weekly forecast is required."
        guidance = FORECAST_STATUS_GUIDANCE.get(status)
        return f"{reason} {guidance}" if guidance else reason
    try:
        validate_forecast_periods(predictions, run.as_of_date)
    except ValueError as error:
        return str(error)
    if len(predictions) < policy.lead_time_weeks + policy.review_interval_weeks:
        return "Forecast does not cover lead time plus review interval. Generate a new forecast."
    if safety_stock_estimate(policy, accuracy.rmse) is None:
        return "Service-level safety stock requires weekly test RMSE. Load an evaluated forecast with RMSE or use fixed safety stock."
    return None


def live_forecast_issue(run: ForecastRun, today: date) -> str | None:
    if run.as_of_date != today:
        return "Live decisions require a forecast for today's Monday review"
    return None
