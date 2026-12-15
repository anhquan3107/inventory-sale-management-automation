"""Small per-product weekly model; fixed configuration, no final-test tuning."""
from datetime import timedelta
from importlib.metadata import version
from math import isfinite
from platform import python_version

from services.forecast_features import FEATURE_NAMES, FEATURE_VERSION, MAX_LAG, make_features, training_examples
from services.forecast_price_features import (
    FUTURE_PRICE_POLICY, PRICE_FEATURE_NAMES, PRICE_FEATURE_VERSION, make_price_features, valid_prices,
)


MIN_TRAINING_ROWS = 24
MIN_HISTORY = MAX_LAG + MIN_TRAINING_ROWS
BOOSTING_ROUNDS = 80
PARAMETERS = {
    "objective": "reg:squarederror", "eval_metric": "mae", "tree_method": "hist",
    "max_depth": 2, "eta": 0.05, "min_child_weight": 3, "lambda": 5.0,
    "subsample": 1.0, "colsample_bytree": 1.0, "seed": 42, "nthread": 1,
}


def model_metadata() -> dict:
    return {"library_version": version("xgboost"), "numpy_version": version("numpy"),
            "scipy_version": version("scipy"), "python_version": python_version(),
            "feature_version": FEATURE_VERSION, "features": FEATURE_NAMES[:],
            "parameters": dict(PARAMETERS), "boosting_rounds": BOOSTING_ROUNDS,
            "minimum_history": MIN_HISTORY, "minimum_training_rows": MIN_TRAINING_ROWS,
            "price_variant": {"enabled_in_api": False, "model_name": "xgboost_price", "feature_version": PRICE_FEATURE_VERSION,
                              "features": FEATURE_NAMES + PRICE_FEATURE_NAMES,
                              "future_price_policy": FUTURE_PRICE_POLICY,
                              "availability": "only completed native price weeks before each forecast origin"},
            "strategy": "per_product_weekly_recursive", "negative_prediction_policy": "clip_to_zero"}


def forecast_weekly(history: list[dict], horizon: int, *, use_prices: bool = False) -> list[float]:
    if len(history) < MIN_HISTORY or horizon < 1:
        raise ValueError(f"XGBoost requires at least {MIN_HISTORY} weekly observations and a positive horizon")
    # Lazy imports keep pure feature and baseline calculations independent of native libraries.
    import numpy as np
    import xgboost as xgb

    features, labels = training_examples(history)
    prices = [row.get("unit_price") for row in history] if use_prices else []
    names = FEATURE_NAMES + PRICE_FEATURE_NAMES if use_prices else FEATURE_NAMES
    if use_prices:
        if not valid_prices(prices):
            raise ValueError("Price-aware XGBoost requires complete historical prices")
        for index, row in enumerate(features, start=MAX_LAG):
            row.extend(make_price_features(prices[:index]))
    training = xgb.DMatrix(np.asarray(features, dtype=np.float32), label=labels, feature_names=names)
    model = xgb.train(dict(PARAMETERS), training, num_boost_round=BOOSTING_ROUNDS)
    values = [float(row["quantity"]) for row in history]
    target = history[-1]["period_start"] + timedelta(weeks=1)
    predictions = []
    for _ in range(horizon):
        features = make_features(values, target)
        if use_prices:
            features.extend(make_price_features(prices))
        row = np.asarray([features], dtype=np.float32)
        prediction = float(model.predict(xgb.DMatrix(row, feature_names=names))[0])
        if not isfinite(prediction):
            raise ValueError("XGBoost produced a nonfinite prediction")
        prediction = max(0.0, prediction)
        predictions.append(prediction)
        # Later steps use earlier predictions, never unavailable future actuals.
        values.append(prediction)
        if use_prices:
            prices.append(prices[-1])  # Declared carry-forward scenario, not actual future price.
        target += timedelta(weeks=1)
    return predictions
