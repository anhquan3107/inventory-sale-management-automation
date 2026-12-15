"""Past-only weekly features shared by XGBoost training and future prediction."""
from datetime import date, timedelta
from math import isfinite
from statistics import mean, pstdev


FEATURE_VERSION = "weekly-lags-v1"
MAX_LAG = 8
FEATURE_NAMES = ["lag_1", "lag_2", "lag_4", "lag_8", "mean_4", "std_4",
                 "mean_8", "std_8", "target_month", "target_iso_week"]


def make_features(past: list[float], target_date: date) -> list[float]:
    if len(past) < MAX_LAG:
        raise ValueError("Weekly features require at least eight preceding observations")
    if any(not isfinite(value) or value < 0 for value in past):
        raise ValueError("Sales history must contain finite, nonnegative quantities")
    return [past[-1], past[-2], past[-4], past[-8], mean(past[-4:]), pstdev(past[-4:]),
            mean(past[-8:]), pstdev(past[-8:]), float(target_date.month),
            float(target_date.isocalendar().week)]


def validate_weekly_history(history: list[dict]) -> None:
    for index, row in enumerate(history):
        day = row["period_start"]
        if not isinstance(day, date) or day.weekday() != 0:
            raise ValueError("XGBoost history requires Monday weekly period dates")
        if index and day != history[index - 1]["period_start"] + timedelta(weeks=1):
            raise ValueError("XGBoost weekly history must be contiguous")
        if not isfinite(row["quantity"]) or row["quantity"] < 0:
            raise ValueError("Sales history must contain finite, nonnegative quantities")


def training_examples(history: list[dict]) -> tuple[list[list[float]], list[float]]:
    validate_weekly_history(history)
    quantities = [float(row["quantity"]) for row in history]
    features, labels = [], []
    for index in range(MAX_LAG, len(history)):
        # Never include the target observation in its own feature window.
        features.append(make_features(quantities[:index], history[index]["period_start"]))
        labels.append(quantities[index])
    return features, labels
