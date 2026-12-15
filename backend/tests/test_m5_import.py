import csv
from datetime import date, timedelta
import importlib.util
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from test_forecast_dss import DatabaseFixture
from models.forecast_evidence import ForecastCoverage, ForecastBacktestPoint
from models.inventory import Inventory
from models.inventory_log import InventoryLog
from models.product import Product
from models.sales_order import SalesOrder
from models.sales_item import SalesItem
from services.forecast_data_prep import get_history
from services.forecast_engine import generate_forecast_run, list_forecast_accuracy
from utils.scripts.import_m5 import import_m5, load_m5


class M5ImportTests(DatabaseFixture):
    def setUp(self):
        super().setUp()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name)
        self.days = 728
        self.start = date(2014, 1, 6)
        self.columns = [f"d_{index + 1}" for index in range(self.days)]
        self.sales_headers = ["id", "item_id", "dept_id", "cat_id", "store_id", "state_id", *self.columns]
        self.calendar = [{"d": column, "date": (self.start + timedelta(days=index)).isoformat(),
                          "wm_yr_wk": 10000 + (index + 2) // 7}
                         for index, column in enumerate(self.columns)]
        self.rows = []
        for store in ("CA_1", "CA_2"):
            for index in range(22, 0, -1):
                item = f"FOODS_1_{index:03}"
                row = {"id": f"{item}_{store}_evaluation", "item_id": item, "dept_id": "FOODS_1",
                       "cat_id": "FOODS", "store_id": store, "state_id": "CA"}
                row.update({column: str(0 if day > 0 and day % 13 == 0 else 1 + index + day % 7)
                            for day, column in enumerate(self.columns)})
                self.rows.append(row)
        self.write()

    def write(self):
        with (self.path / "calendar.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=["d", "date", "wm_yr_wk"])
            writer.writeheader()
            writer.writerows(self.calendar)
        with (self.path / "sales_train_evaluation.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=self.sales_headers)
            writer.writeheader()
            writer.writerows(self.rows)

        with (self.path / "sell_prices.csv").open("w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["store_id", "item_id", "wm_yr_wk", "sell_price"])
            writer.writerows((store, f"FOODS_1_{item:03}", week, "2.50")
                             for store in ("CA_1", "CA_2") for item in range(1, 23)
                             for week in sorted({row["wm_yr_wk"] for row in self.calendar}))

    def test_default_store_and_twenty_ids_are_deterministic_not_volume_ranked(self):
        dataset = load_m5(self.path)
        self.assertEqual(dataset, load_m5(self.path))
        self.assertEqual(dataset["configuration"]["item_ids"], [f"FOODS_1_{i:03}" for i in range(1, 21)])
        self.assertEqual(dataset["configuration"]["store_id"], "CA_1")
        self.rows.reverse()
        self.write()
        reordered = load_m5(self.path)
        self.assertEqual(dataset["items"], reordered["items"])
        self.assertNotEqual(dataset["version"], reordered["version"])  # Raw byte checksums identify each release.

    def test_import_is_idempotent_and_leaves_stock_unchanged(self):
        existing_product = self.product()
        self.db.add(Inventory(product_id=existing_product.id, quantity_on_hand=90))
        self.db.commit()
        dataset = load_m5(self.path)
        first = import_m5(self.db, dataset)
        second = import_m5(self.db, dataset)
        self.assertGreater(first["orders_created"], 0)
        self.assertEqual(second["orders_created"], 0)
        self.assertEqual(first["product_ids"], second["product_ids"])
        self.assertEqual(set(self.db.scalars(select(SalesOrder.sales_channel))), {"OFFLINE"})
        self.assertEqual(self.db.scalar(select(func.sum(SalesItem.quantity))), first["units"])
        self.assertEqual(self.db.scalar(select(func.count(Product.id))), 21)
        self.assertEqual(self.db.scalar(select(func.count(SalesOrder.id))), first["orders_created"])
        self.assertEqual(self.db.scalar(select(func.count(InventoryLog.id))), 0)
        self.assertEqual(self.db.scalar(select(func.sum(Inventory.quantity_on_hand))), 90)
        coverage = self.db.get(ForecastCoverage, first["product_ids"][0])
        self.assertEqual(coverage.configuration["dept_id"], "FOODS_1")
        self.assertEqual(coverage.configuration["history_store"], "sales_items")

    def test_all_current_models_run_and_evidence_is_saved_for_twenty_products(self):
        result = import_m5(self.db, load_m5(self.path))
        run = generate_forecast_run(self.db, 1, 8, 6, result["product_ids"], date(2016, 1, 4))
        self.assertEqual(run["total_products"], 20)
        self.assertEqual(run["forecasts_created"], 20 * 14)
        weekly = list_forecast_accuracy(self.db, "weekly", run["run_id"])["items"]
        for product in weekly:
            self.assertEqual(product["details"]["status"], "evaluated")
            self.assertEqual(set(product["details"]["comparison"]), {"naive", "moving_average", "exponential_smoothing", "xgboost"})
            self.assertEqual(product["details"]["history_store"], "sales_items")
            self.assertTrue(product["details"]["candidate_status"]["xgboost"]["eligible"])
            self.assertEqual(product["training_points"], 104)
        monthly = list_forecast_accuracy(self.db, "monthly", run["run_id"])["items"]
        self.assertTrue(all("xgboost" not in item["details"]["comparison"] for item in monthly))
        self.assertEqual(self.db.scalar(select(func.count(ForecastBacktestPoint.id)).where(
            ForecastBacktestPoint.granularity == "weekly")), 20 * 128)

    def test_weekly_monthly_and_historical_cutoff_do_not_read_future_actuals(self):
        result = import_m5(self.db, load_m5(self.path))
        pid = result["product_ids"][0]
        cutoff = self.start + timedelta(weeks=10)
        weekly = get_history(self.db, pid, "weekly", cutoff)
        expected = sum(int(self.rows[21][column]) for column in self.columns[:7])
        self.assertEqual(weekly["rows"][0]["quantity"], expected)
        self.assertEqual(len(weekly["rows"]), 10)
        row = self.db.scalar(select(SalesItem).join(SalesOrder).where(
            SalesItem.product_id == pid, SalesOrder.external_reference == f"M5/CA_1/{cutoff}"))
        row.quantity = 99999
        self.db.commit()
        self.assertEqual(get_history(self.db, pid, "weekly", cutoff), weekly)
        monthly = get_history(self.db, pid, "monthly", date(2014, 3, 15))
        self.assertEqual([row["period_start"] for row in monthly["rows"]], [date(2014, 2, 1)])

    def test_regular_offline_sales_are_excluded_from_m5_history(self):
        result = import_m5(self.db, load_m5(self.path))
        pid = result["product_ids"][0]
        cutoff = date(2016, 1, 4)
        history = get_history(self.db, pid, "weekly", cutoff)
        self.sale(pid, date(2015, 1, 1), 10)
        self.db.scalar(select(SalesOrder).order_by(SalesOrder.id.desc())).sales_channel = "OFFLINE"
        self.db.commit()
        self.assertEqual(get_history(self.db, pid, "weekly", cutoff), history)

    def test_changed_values_and_conflicting_releases_are_rejected(self):
        dataset = load_m5(self.path)
        first = import_m5(self.db, dataset)
        row = self.db.scalar(select(SalesItem).where(SalesItem.product_id == first["product_ids"][0]))
        row.quantity += 1
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "Existing sales differ"):
            import_m5(self.db, dataset)
        self.rows[21]["d_1"] = "100"
        self.write()
        changed = load_m5(self.path)
        self.assertNotEqual(dataset["version"], changed["version"])
        with self.assertRaisesRegex(ValueError, "Conflicting M5 source"):
            import_m5(self.db, changed)

    def test_leading_zeros_are_not_artificial_training_history(self):
        self.rows[21].update({column: "0" for column in self.columns[:10]})
        self.write()
        result = import_m5(self.db, load_m5(self.path))
        pid = result["product_ids"][0]
        self.assertEqual(self.db.get(ForecastCoverage, pid).observed_from, self.start + timedelta(days=10))
        history = get_history(self.db, pid, "weekly", date(2016, 1, 4))
        self.assertEqual(history["rows"][0]["period_start"], self.start + timedelta(weeks=2))

    def test_zero_series_missing_calendar_and_missing_headers(self):
        self.rows[21].update({column: "0" for column in self.columns})
        self.write()
        result = import_m5(self.db, load_m5(self.path))
        from services.forecast_evaluation import evaluate
        history = get_history(self.db, result["product_ids"][0], "weekly", date(2016, 1, 4))
        self.assertEqual(evaluate(history["rows"], 8, "weekly")["status"], "no_sales_signal")
        self.calendar.pop()
        self.write()
        with self.assertRaisesRegex(ValueError, "missing a sales day"):
            load_m5(self.path)
        with (self.path / "calendar.csv").open("w") as file:
            file.write("wrong_header,date\nd_1,2014-01-06\n")
        with self.assertRaisesRegex(ValueError, "missing required"):
            load_m5(self.path)

    def test_explicit_selection_and_store_identity(self):
        items = [f"FOODS_1_{i:03}" for i in range(2, 22)]
        subset = load_m5(self.path, store="CA_2", items=items)
        self.assertEqual(subset["configuration"]["item_ids"], items)
        self.assertEqual(subset["configuration"]["selection"], "explicit_item_ids")
        for items in (["missing"] * 20, {"not": "a list"}, [None] * 20):
            with self.assertRaises(ValueError):
                load_m5(self.path, items=items)
        with self.assertRaisesRegex(ValueError, "Expected"):
            load_m5(self.path, store="TX_1")

    def test_invalid_quantities_calendar_and_duplicates_fail_before_writes(self):
        for value in ("", "-1", "1.5", "NaN", "2147483648"):
            with self.subTest(value=value):
                self.rows[21]["d_1"] = value
                self.write()
                with self.assertRaisesRegex(ValueError, "row"):
                    load_m5(self.path)
        self.rows[21]["d_1"] = "2"
        self.calendar[1]["date"] = self.calendar[0]["date"]
        self.write()
        with self.assertRaisesRegex(ValueError, "consecutive"):
            load_m5(self.path)
        self.calendar[1]["date"] = (self.start + timedelta(days=1)).isoformat()
        self.rows.append(self.rows[21].copy())
        self.write()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load_m5(self.path)
        self.assertEqual(self.db.scalar(select(func.count(Product.id))), 0)

    def test_dry_run_cli_and_import_rollback(self):
        script = Path(__file__).resolve().parents[1] / "app/utils/scripts/import_m5.py"
        result = subprocess.run([sys.executable, str(script), str(self.path), "--dry-run"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["configuration"]["history_store"], "sales_items")
        self.assertEqual(self.db.scalar(select(func.count(Product.id))), 0)
        from unittest.mock import patch
        with patch("utils.scripts.m5_sales.SalesItem", side_effect=ValueError("Insertion failure")):
            with self.assertRaisesRegex(ValueError, "Insertion failure"):
                import_m5(self.db, load_m5(self.path))
        self.assertEqual(self.db.scalar(select(func.count(Product.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(ForecastCoverage.product_id))), 0)

    def test_migration_upgrade_downgrade_and_postgres_sql(self):
        path = Path(__file__).resolve().parents[1] / "app/migrations/versions/c2d12eabc906_daily_demand.py"
        spec = importlib.util.spec_from_file_location("daily_demand_migration", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        product_id = self.product().id
        self.db.add(Inventory(product_id=product_id, quantity_on_hand=90))
        self.db.commit()
        self.db.close()
        with self.engine.begin() as connection:
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                connection.execute(text("INSERT INTO daily_demand VALUES (:product_id, :day, 1)"),
                                   {"product_id": product_id, "day": self.start})
                migration.downgrade()
                self.assertEqual(connection.execute(select(Inventory.quantity_on_hand)).scalar(), 90)
        output = StringIO()
        with Operations.context(MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output})):
            migration.upgrade()
            migration.downgrade()
        self.assertIn("CREATE TABLE daily_demand", output.getvalue())
