from decimal import Decimal, ROUND_CEILING
from statistics import NormalDist

from models.replenishment import ReplenishmentPolicy


def safety_stock_estimate(policy: ReplenishmentPolicy, weekly_rmse: Decimal | None) -> dict | None:
    if policy.service_level is None:
        return {"mode": "fixed", "units": policy.safety_stock}
    if weekly_rmse is None or not weekly_rmse.is_finite() or weekly_rmse < 0:
        return None

    weeks = policy.lead_time_weeks + policy.review_interval_weeks
    z = Decimal(str(NormalDist().inv_cdf(policy.service_level / 100)))
    buffer = z * weekly_rmse * Decimal(weeks).sqrt()
    return {
        "mode": "service_level",
        "units": int(buffer.to_integral_value(rounding=ROUND_CEILING)),
        "service_level": policy.service_level,
        "weekly_rmse": str(weekly_rmse),
        "z_score": str(z),
        "error_source": "held_out_weekly_test_rmse",
    }
