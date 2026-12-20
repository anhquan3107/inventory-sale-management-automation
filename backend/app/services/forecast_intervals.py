from decimal import Decimal
from math import isfinite
from statistics import NormalDist


INTERVAL_LEVEL = 0.90
INTERVAL_METHOD = "validation_rmse_normal_90"
Z_SCORE = Decimal(str(NormalDist().inv_cdf((1 + INTERVAL_LEVEL) / 2)))


def pooled_validation_rmse(details: dict, selected_model: str) -> float | None:
    if details.get("status") != "evaluated":
        return None
    validation = details.get("comparison", {}).get(selected_model, {}).get("validation", {}).get("overall", {})
    rmse = validation.get("rmse")
    if isinstance(rmse, (int, float)) and isfinite(rmse) and rmse >= 0:
        return rmse
    return None


def prediction_bounds(point: Decimal, rmse: float | None) -> tuple[Decimal | None, Decimal | None]:
    if rmse is None:
        return None, None
    margin = Z_SCORE * Decimal(str(rmse))
    return round(max(Decimal(0), point - margin), 2), round(point + margin, 2)
