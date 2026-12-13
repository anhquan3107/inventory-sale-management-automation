"""Deterministic, forecasting-only M5 subset import using the standard library."""
from __future__ import annotations

import argparse
import csv
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.append(str(Path(__file__).resolve().parents[2]))

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from models.daily_demand import DailyDemand
from models.forecast_evidence import ForecastCoverage
from models.product import Product
from models.m5_price import M5Price
from utils.scripts.m5_price_loader import load_prices


IMPORTER_VERSION = "m5-v1"
DAY_COLUMN = re.compile(r"d_([1-9][0-9]*)$")


def file_checksum(path: Path) -> str:
    checksum = sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def checked_reader(file, required: set[str]) -> csv.DictReader:
    reader = csv.DictReader(file)
    headers = reader.fieldnames or []
    if len(headers) != len(set(headers)) or not required.issubset(headers):
        raise ValueError(f"Duplicate headers or missing required columns: {sorted(required)}")
    return reader


def load_m5(data_dir: Path, store: str = "CA_1", products: int = 20,
            sales_file: str = "sales_train_evaluation.csv", items: list[str] | None = None,
            with_prices: bool = False) -> dict:
    if not 1 <= products <= 100:
        raise ValueError("products must be between 1 and 100")
    if not re.fullmatch(r"[A-Z]{2}_[1-9][0-9]*", store):
        raise ValueError("Use a store identifier such as CA_1")
    if items is not None and (not isinstance(items, list) or len(items) != products
                              or any(not isinstance(item, str) or not item.strip() for item in items)
                              or len(set(items)) != len(items)):
        raise ValueError("items must contain exactly the requested number of distinct item IDs")
    if Path(sales_file).name != sales_file:
        raise ValueError("sales_file must be a filename within data_dir")
    calendar_path, sales_path = data_dir / "calendar.csv", data_dir / sales_file
    checksums = {"calendar.csv": file_checksum(calendar_path), sales_file: file_checksum(sales_path)}
    if with_prices:
        checksums["sell_prices.csv"] = file_checksum(data_dir / "sell_prices.csv")
    calendar = {}
    calendar_weeks = {}
    with calendar_path.open(newline="", encoding="utf-8-sig") as file:
        reader = checked_reader(file, {"d", "date", "wm_yr_wk"} if with_prices else {"d", "date"})
        for line, row in enumerate(reader, 2):
            try:
                day_id = row["d"]
                if not DAY_COLUMN.fullmatch(day_id) or day_id in calendar:
                    raise ValueError("Invalid or duplicate d identifier")
                calendar[day_id] = date.fromisoformat(row["date"])
                if with_prices:
                    week = int(row["wm_yr_wk"])
                    day = calendar[day_id]
                    start = day - timedelta(days=(day.weekday() - 5) % 7)
                    if week in calendar_weeks and calendar_weeks[week] != start:
                        raise ValueError("Retailer week maps to inconsistent calendar dates")
                    calendar_weeks[week] = start
            except (TypeError, ValueError, KeyError) as error:
                raise ValueError(f"calendar.csv row {line}: {error}") from error

    # Select by identifiers, not sales volume or test-period outcomes. Keep at most N rows in memory.
    selected = {}
    seen = set()
    with sales_path.open(newline="", encoding="utf-8-sig") as file:
        reader = checked_reader(file, {"item_id", "store_id", "dept_id", "cat_id", "state_id"})
        day_columns = sorted((name for name in reader.fieldnames if DAY_COLUMN.fullmatch(name)),
                             key=lambda name: int(name[2:]))
        if not day_columns or [int(name[2:]) for name in day_columns] != list(range(1, len(day_columns) + 1)):
            raise ValueError("Sales columns must contain consecutive d_1 through d_N")
        if any(name not in calendar for name in day_columns):
            raise ValueError("Calendar is missing a sales day")
        dates = [calendar[name] for name in day_columns]
        if any(day != dates[0] + timedelta(days=index) for index, day in enumerate(dates)):
            raise ValueError("Sales dates must be unique and consecutive in calendar.csv")
        if dates[-1] > date.today():
            raise ValueError("Observed sales dates cannot be in the future")
        wanted = set(items) if items is not None else None
        for line, row in enumerate(reader, 2):
            if row["store_id"] != store:
                continue
            item = row["item_id"]
            if not item or item in seen:
                raise ValueError(f"Duplicate or empty item ID in store {store}, row {line}")
            seen.add(item)
            if wanted is not None and item not in wanted:
                continue
            if wanted is None and len(selected) == products and item > max(selected):
                continue
            quantities = []
            try:
                for column in day_columns:
                    raw = row[column]
                    if raw is None or not re.fullmatch(r"[0-9]+", raw):
                        raise ValueError(f"{column} must be a nonnegative integer, not missing")
                    value = int(raw)
                    if value > 2_147_483_647:
                        raise ValueError(f"{column} exceeds the supported integer range")
                    quantities.append(value)
                if not row["cat_id"] or not row["dept_id"] or row["state_id"] != store.split("_")[0]:
                    raise ValueError("Invalid category, department, or state metadata")
            except (TypeError, ValueError, KeyError) as error:
                raise ValueError(f"{sales_file} row {line}, item {item}: {error}") from error
            first_sale = next((index for index, quantity in enumerate(quantities) if quantity > 0), 0)
            selected[item] = {"item_id": item, "department": row["dept_id"], "category": row["cat_id"],
                              "state": row["state_id"], "observed_from": dates[first_sale],
                              "quantities": quantities[first_sale:]}
            if wanted is None and len(selected) > products:
                del selected[max(selected)]
    if len(selected) != products:
        raise ValueError(f"Expected {products} items in {store}; found {len(selected)} matching items")
    if with_prices and len(set(calendar_weeks.values())) != len(calendar_weeks):
        raise ValueError("Multiple retailer-week identifiers map to the same calendar week")
    prices = load_prices(data_dir / "sell_prices.csv", store, selected, calendar_weeks) if with_prices else {}
    for item, records in prices.items():
        by_week = {record["week_start"]: record for record in records}
        for index, quantity in enumerate(selected[item]["quantities"]):
            day = selected[item]["observed_from"] + timedelta(days=index)
            week_start = day - timedelta(days=(day.weekday() - 5) % 7)
            if quantity > 0 and week_start not in by_week:
                raise ValueError(f"Missing price for positive sales: {item}, {day}")
    # Rehash after parsing so a concurrently replaced file cannot be labelled with an old checksum.
    if checksums != {name: file_checksum(data_dir / name) for name in checksums}:
        raise ValueError("Source files changed during import preparation; retry with stable files")
    config = {"importer": IMPORTER_VERSION, "source_url": "https://www.kaggle.com/competitions/m5-forecasting-accuracy/data",
              "store_id": store, "item_ids": sorted(selected),
              "selection": "explicit_item_ids" if items is not None else "lexicographic_item_ids",
              "files": checksums, "sales_file": sales_file, "timezone": "UTC", "history_store": "daily_demand_v1",
              "date_basis": "source calendar dates preserved as UTC date labels; no timestamp conversion",
              "leading_zeros": "omit before first positive sale; not evidence of listing or stock availability",
              "all_zero_series": "retain full dates and flag no_sales_signal during evaluation",
              "coverage_assumption": "complete reported daily sales after first sale; demand may be stock-constrained",
              "inventory": "unknown; not synthesized", "product_unit_price": "0 placeholder; price not imported",
              "raw_observed_from": dates[0].isoformat(), "observed_through": dates[-1].isoformat()}
    if with_prices:
        config.update(importer="m5-v2", price_history="m5_prices_v1",
            price_week="Saturday-Friday; preserve wm_yr_wk, not ISO week",
            price_availability="reported prices become available after their native week ends",
            product_unit_price="last completed historical price at dataset end; display only, not current price or supplier cost")
    checksum = sha256(json.dumps(config, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    result = {"configuration": config, "checksum": checksum, "version": f"{config['importer']}-{checksum[:24]}",
              "items": [selected[item] for item in sorted(selected)], "observed_through": dates[-1]}
    if with_prices:
        result["prices"] = prices
    return result


def coverage_configuration(dataset: dict, item: dict) -> dict:
    return {**dataset["configuration"], "item_id": item["item_id"], "dept_id": item["department"],
            "cat_id": item["category"], "state_id": item["state"], "checksum": dataset["checksum"]}


def import_m5(db: Session, dataset: dict) -> dict:
    version, config = dataset["version"], dataset["configuration"]
    existing = list(db.scalars(select(ForecastCoverage).where(ForecastCoverage.dataset_version == version).order_by(ForecastCoverage.product_id)))
    if existing:
        if len(existing) != len(dataset["items"]) or any(row.configuration != coverage_configuration(dataset, item)
                                                       for row, item in zip(existing, dataset["items"])):
            raise ValueError("Existing dataset metadata is incomplete or changed; inspect it instead of overwriting")
        for row, item in zip(existing, dataset["items"]):
            actual = db.execute(select(DailyDemand.day, DailyDemand.quantity).where(
                DailyDemand.product_id == row.product_id).order_by(DailyDemand.day)).all()
            expected = [(item["observed_from"] + timedelta(days=index), quantity)
                        for index, quantity in enumerate(item["quantities"])]
            if (row.source != "m5" or row.observed_from != item["observed_from"]
                    or row.observed_through != dataset["observed_through"] or actual != expected):
                raise ValueError("Existing dataset observations or coverage are incomplete; inspect rather than reseeding")
            if "prices" in dataset:
                saved = db.execute(select(M5Price.wm_yr_wk, M5Price.week_start, M5Price.week_end, M5Price.sell_price).where(
                    M5Price.product_id == row.product_id).order_by(M5Price.week_start)).all()
                expected_prices = [(p["wm_yr_wk"], p["week_start"], p["week_end"], p["sell_price"])
                                   for p in dataset["prices"][item["item_id"]]]
                if saved != expected_prices:
                    raise ValueError("Existing price history changed or is incomplete; inspect rather than overwriting")
        ids, created = [row.product_id for row in existing], False
    else:
        ids = []
        try:
            for item in dataset["items"]:
                price_rows = dataset.get("prices", {}).get(item["item_id"], [])
                completed_prices = [row for row in price_rows if row["week_end"] <= dataset["observed_through"]]
                product = Product(sku=f"M5-{dataset['checksum'][:12]}-{config['store_id']}-{item['item_id']}",
                                  name=f"M5 {item['item_id']} ({config['store_id']})", category=item["category"],
                                  unit_price=completed_prices[-1]["sell_price"] if completed_prices else Decimal(0), is_active=True)
                db.add(product)
                db.flush()
                ids.append(product.id)
                db.add(ForecastCoverage(product_id=product.id, observed_from=item["observed_from"],
                    observed_through=dataset["observed_through"], source="m5", dataset_version=version,
                    configuration=coverage_configuration(dataset, item)))
                rows = [{"product_id": product.id, "day": item["observed_from"] + timedelta(days=index), "quantity": value}
                        for index, value in enumerate(item["quantities"])]
                for offset in range(0, len(rows), 2000):
                    db.execute(insert(DailyDemand), rows[offset:offset + 2000])
                if price_rows:
                    db.execute(insert(M5Price), [{"product_id": product.id, **row} for row in price_rows])
            db.commit()
            created = True
        except Exception:
            db.rollback()
            raise
    cutoff = dataset["observed_through"] + timedelta(days=1)
    cutoff -= timedelta(days=cutoff.weekday())
    result = {"dataset_version": version, "checksum": dataset["checksum"], "created": created,
            "store_id": config["store_id"], "product_ids": ids, "item_ids": config["item_ids"],
            "observed_through": dataset["observed_through"].isoformat(), "configuration": config,
            "products": [{"product_id": pid, "item_id": item["item_id"], "observed_from": item["observed_from"].isoformat(),
                          "daily_points": len(item["quantities"])} for pid, item in zip(ids, dataset["items"])],
            "forecast_request": {"product_ids": ids, "as_of_date": cutoff.isoformat(), "weekly_horizon": 8, "monthly_horizon": 6}}
    if "prices" in dataset:
        result["price_records"] = sum(len(rows) for rows in dataset["prices"].values())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--store", default="CA_1")
    parser.add_argument("--products", type=int, default=20)
    parser.add_argument("--sales-file", default="sales_train_evaluation.csv")
    parser.add_argument("--items-file", type=Path, help="Optional JSON array of fixed item IDs")
    parser.add_argument("--with-prices", action="store_true", help="Import sell_prices.csv as a new m5-v2 dataset")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print a manifest without connecting to the database")
    args = parser.parse_args()
    try:
        items = json.loads(args.items_file.read_text()) if args.items_file else None
        dataset = load_m5(args.data_dir, args.store, args.products, args.sales_file, items, args.with_prices)
        if args.dry_run:
            print(json.dumps({"dataset_version": dataset["version"], "checksum": dataset["checksum"],
                              "configuration": dataset["configuration"]}, indent=2))
        else:
            from database.session import SessionLocal, engine
            engine.echo = False  # Keep stdout a reusable JSON import manifest, not SQL logs.
            with SessionLocal() as db:
                print(json.dumps(import_m5(db, dataset), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"M5 import failed: {error}\n")


if __name__ == "__main__":
    main()
