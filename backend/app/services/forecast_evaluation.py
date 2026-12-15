"""Pure forecasting and chronological evaluation functions shared by tests and API."""
from math import sqrt
from statistics import mean
from datetime import date

from services.forecast_xgboost import MIN_HISTORY, forecast_weekly
from services.forecast_features import MAX_LAG
from services.forecast_price_features import FUTURE_PRICE_POLICY, valid_prices


MODEL_NAMES = ("naive", "moving_average", "exponential_smoothing")
WEEKLY_MODEL_NAMES = (*MODEL_NAMES, "xgboost", "xgboost_price")
MODEL_CONFIG = {"moving_average_window": 4, "smoothing_alpha": 0.35}


def predict(history: list[float], horizon: int, model_name: str,
            *, periods: list[date] | None = None, prices: list[float | None] | None = None) -> list[float]:
    if not history or horizon < 1 or model_name not in WEEKLY_MODEL_NAMES:
        raise ValueError("A supported model, nonempty history, and positive horizon are required")
    if any(value < 0 for value in history):
        raise ValueError("Sales quantities must be nonnegative")
    if model_name in ("xgboost", "xgboost_price"):
        if periods is None or len(periods) != len(history):
            raise ValueError("XGBoost requires a date for each historical quantity")
        rows = [{"period_start": day, "quantity": value} for day, value in zip(periods, history)]
        if model_name == "xgboost_price":
            if prices is None or len(prices) != len(history):
                raise ValueError("Price-aware XGBoost requires one historical price per quantity")
            for row, price in zip(rows, prices):
                row["unit_price"] = price
            return forecast_weekly(rows, horizon, use_prices=True)
        return forecast_weekly(rows, horizon)
    if model_name == "naive":
        return [history[-1]] * horizon
    if model_name == "exponential_smoothing":
        level = history[0]
        for value in history[1:]:
            level = 0.35 * value + 0.65 * level
        return [level] * horizon
    values = history[:]
    predictions = []
    for _ in range(horizon):
        prediction = mean(values[-4:])
        predictions.append(prediction)
        values.append(prediction)
    return predictions


def metrics(points: list[dict]) -> dict:
    if not points:
        return dict(mae=None, rmse=None, mape=None, bias=None, wape=None, points=0)
    errors = [p["predicted"] - p["actual"] for p in points]
    nonzero = [p for p in points if p["actual"] != 0]
    total = sum(p["actual"] for p in points)
    return {
        "mae": mean(abs(e) for e in errors),
        "rmse": sqrt(mean(e * e for e in errors)),
        "mape": mean(abs((p["predicted"] - p["actual"]) / p["actual"])
                     for p in nonzero) * 100 if nonzero else None,
        "bias": mean(errors),
        "wape": sum(abs(e) for e in errors) / total * 100 if total else None,
        "points": len(points),
    }


def evaluate(history: list[dict], horizon: int, granularity: str, *, enable_price_model: bool = False) -> dict:
    values = [row["quantity"] for row in history]
    minimum = 8 if granularity == "weekly" else 4
    result = {"status": "insufficient_history", "selected_model": "unavailable",
              "points": [], "comparison": {}, "test_metrics": metrics([]),
              "candidate_status": {"xgboost": {"eligible": False,
                  "reason": "weekly_only" if granularity != "weekly" else "insufficient_evaluation"}}}
    result["candidate_status"]["xgboost_price"] = {
        "eligible": False, "reason": "disabled_by_configuration" if not enable_price_model else (
            "weekly_only" if granularity != "weekly" else "insufficient_evaluation"),
        "future_price_policy": FUTURE_PRICE_POLICY,
    }
    if len(values) < minimum:
        return result
    if not any(values):
        result["status"] = "no_sales_signal"
        return result
    result.update(status="insufficient_evaluation", selected_model="moving_average")
    test_start = len(values) - horizon
    origins = sorted(i for i in (test_start - horizon * k for k in (1, 2, 3)) if i >= minimum)
    if not origins:
        return result
    candidates = list(MODEL_NAMES)
    if granularity == "weekly" and origins[0] >= MIN_HISTORY:
        candidates.append("xgboost")
        result["candidate_status"]["xgboost"] = {
            "eligible": True, "reason": None, "required_training_history": MIN_HISTORY,
            "earliest_origin_training_points": origins[0],
            "final_fit_training_rows": len(values) - MAX_LAG,
        }
    else:
        result["candidate_status"]["xgboost"] = {
            "eligible": False,
            "reason": "weekly_only" if granularity != "weekly" else "insufficient_history_at_earliest_validation_origin",
            "required_training_history": MIN_HISTORY,
            "earliest_origin_training_points": origins[0],
        }
    prices = [row.get("unit_price") for row in history]
    price_status = result["candidate_status"]["xgboost_price"]
    if not enable_price_model:
        price_status["reason"] = "disabled_by_configuration"
    elif result["candidate_status"]["xgboost"]["eligible"] and valid_prices(prices):
        candidates.append("xgboost_price")
        price_status.update(eligible=True, reason=None)
    else:
        price_status["reason"] = (result["candidate_status"]["xgboost"]["reason"]
                                  if not result["candidate_status"]["xgboost"]["eligible"]
                                  else "missing_or_incomplete_price_history")
    points = []
    comparison = {}
    for name in candidates:
        for split, starts in (("validation", origins), ("test", [test_start])):
            for origin in starts:
                forecasts = predict(values[:origin], horizon, name,
                                    periods=[row["period_start"] for row in history[:origin]], prices=prices[:origin])
                for step, forecast in enumerate(forecasts, start=1):
                    points.append({"model_name": name, "split": split,
                                   "origin": history[origin]["period_start"],
                                   "target_period": history[origin + step - 1]["period_start"],
                                   "horizon_step": step, "actual": values[origin + step - 1],
                                   "predicted": forecast})
        model_points = [p for p in points if p["model_name"] == name]
        comparison[name] = {
            split: {
                "overall": metrics([p for p in model_points if p["split"] == split]),
                "by_horizon": {str(h): metrics([p for p in model_points
                                                if p["split"] == split and p["horizon_step"] == h])
                               for h in range(1, horizon + 1)},
            } for split in ("validation", "test")
        }
    # Only validation chooses the winner; final test results never influence selection.
    selected = min(candidates, key=lambda name: comparison[name]["validation"]["overall"]["mae"])
    result.update(status="evaluated", selected_model=selected, points=points, comparison=comparison,
                  test_metrics=comparison[selected]["test"]["overall"])
    return result
