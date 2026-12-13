"""Past-only price features. Future prices are assumptions, never held-out actuals."""
from math import isfinite
from statistics import mean

PRICE_FEATURE_VERSION = "weekly-price-lags-v1"
PRICE_FEATURE_NAMES = ["price_lag_1", "price_mean_4", "price_change_1", "price_relative_4"]
FUTURE_PRICE_POLICY = "carry_last_completed_reported_price"


def valid_prices(prices: list) -> bool:
    try:
        return bool(prices) and all(value is not None and isfinite(float(value)) and float(value) > 0 for value in prices)
    except (TypeError, ValueError, OverflowError):
        return False


def make_price_features(past_prices: list[float]) -> list[float]:
    if len(past_prices) < 4 or not valid_prices(past_prices):
        raise ValueError("Price features require positive finite historical prices, including four preceding weeks")
    last = float(past_prices[-1])
    average = mean(float(value) for value in past_prices[-4:])
    return [last, average, last / float(past_prices[-2]) - 1, last / average - 1]
