"""Parse the selected cohort's prices without confusing retailer and ISO weeks."""
import csv
from datetime import timedelta
from decimal import Decimal, InvalidOperation


def load_prices(path, store, items, calendar_weeks):
    result = {item: [] for item in items}
    seen = set()
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        required = {"store_id", "item_id", "wm_yr_wk", "sell_price"}
        headers = reader.fieldnames or []
        if not required.issubset(headers) or len(headers) != len(set(headers)):
            raise ValueError("sell_prices.csv has missing or duplicate headers")
        for line, row in enumerate(reader, 2):
            if row["store_id"] != store or row["item_id"] not in result:
                continue
            try:
                week = int(row["wm_yr_wk"])
                key = (row["item_id"], week)
                price = Decimal(row["sell_price"])
                if key in seen or week not in calendar_weeks:
                    raise ValueError("Duplicate price or unknown retailer week")
                if not price.is_finite() or not 0 < price <= Decimal("9999999999.99") or price != price.quantize(Decimal("0.0001")):
                    raise ValueError("Price must be finite, positive, and have at most four decimal places")
                start = calendar_weeks[week]
                if start.weekday() != 5:
                    raise ValueError("M5 price weeks must start on Saturday")
                seen.add(key)
                result[row["item_id"]].append({"wm_yr_wk": week, "week_start": start,
                    "week_end": start + timedelta(days=6), "sell_price": price.quantize(Decimal("0.0001"))})
            except (ValueError, TypeError, KeyError, InvalidOperation) as error:
                raise ValueError(f"sell_prices.csv row {line}: {error}") from error
    if any(not rows for rows in result.values()):
        raise ValueError("Every selected item must have at least one reported price")
    return {item: sorted(rows, key=lambda row: row["week_start"]) for item, rows in result.items()}
