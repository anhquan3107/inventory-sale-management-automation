import csv
from datetime import date, timedelta
from decimal import Decimal
import importlib.util
from io import StringIO
from pathlib import Path
import tempfile
from unittest.mock import patch

from test_forecast_dss import DatabaseFixture
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from database.dependencies import get_db
from models.daily_demand import DailyDemand
from models.forecast_accuracy import ForecastAccuracy
from models.forecast_evidence import ForecastCoverage, ForecastBacktestPoint
from models.forecast_run import ForecastRun
from models.inventory import Inventory
from models.m5_price import M5Price
from models.product import Product
from models.sales_order import SalesOrder
from models.user import User
from routers.forecast import router
from services.forecast_data_prep import get_history
from services.forecast_engine import generate_forecast_run, list_forecast_accuracy
from services.forecast_evaluation import evaluate
from services.forecast_price_features import make_price_features
from services.forecast_xgboost import forecast_weekly
from utils.scripts.import_m5 import import_m5, load_m5


class M5PriceTests(DatabaseFixture):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.start = date(2014, 1, 4)  # Saturday: native M5 price weeks differ from ISO weeks.
        self.days = 728
        self.calendar = [{"d": f"d_{i + 1}", "date": (self.start + timedelta(days=i)).isoformat(),
                          "wm_yr_wk": 10000 + i // 7} for i in range(self.days + 14)]
        self.sales = {"item_id": "FOODS_1_001", "store_id": "CA_1", "dept_id": "FOODS_1", "cat_id": "FOODS", "state_id": "CA"}
        self.sales.update({f"d_{i + 1}": 10 + i % 7 for i in range(self.days)})
        self.prices = [{"item_id": "FOODS_1_001", "store_id": "CA_1", "wm_yr_wk": 10000 + i,
                        "sell_price": f"{10 + i % 5}.25"} for i in range((self.days + 14) // 7)]
        self.write()

    def write(self):
        for name, rows in (("calendar.csv", self.calendar), ("sales_train_evaluation.csv", [self.sales]), ("sell_prices.csv", self.prices)):
            with (self.path / name).open("w", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)

    def load(self):
        return load_m5(self.path, products=1, with_prices=True)

    def history(self):
        result = import_m5(self.db, self.load())
        cutoff = date.fromisoformat(result["forecast_request"]["as_of_date"])
        return result, get_history(self.db, result["product_ids"][0], "weekly", cutoff)["rows"]

    def test_price_import_is_versioned_exact_and_idempotent(self):
        old = import_m5(self.db, load_m5(self.path, products=1))
        dataset = self.load()
        result = import_m5(self.db, dataset)
        self.assertTrue(result["dataset_version"].startswith("m5-v2-"))
        self.assertNotEqual(result["product_ids"], old["product_ids"])
        self.assertIn("sell_prices.csv", dataset["configuration"]["files"])
        self.assertEqual(result["price_records"], len(self.prices))
        self.assertFalse(import_m5(self.db, self.load())["created"])
        self.assertEqual(self.db.scalar(select(func.count(M5Price.product_id))), len(self.prices))
        self.assertEqual(self.db.scalar(select(func.count(Inventory.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(SalesOrder.id))), 0)
        pid = result["product_ids"][0]
        record = self.db.get(M5Price, (pid, 10000))
        self.assertEqual(record.week_start, self.start)
        self.assertEqual(record.week_end, self.start + timedelta(days=6))
        self.assertEqual(record.sell_price, Decimal("10.2500"))
        record.sell_price += 1
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "price history"):
            import_m5(self.db, dataset)

    def test_completed_price_weeks_and_cutoff_are_enforced(self):
        result, rows = self.history()
        self.assertEqual(rows[0]["period_start"], date(2014, 1, 6))
        self.assertEqual(rows[0]["price_known_through"], "2014-01-10")
        self.assertEqual(rows[0]["unit_price"], 10.25)
        self.assertTrue(all(date.fromisoformat(row["price_known_through"]) < row["period_start"] + timedelta(weeks=1) for row in rows))
        cutoff = date.fromisoformat(result["forecast_request"]["as_of_date"])
        for price in self.db.scalars(select(M5Price).where(M5Price.week_end >= cutoff)):
            price.sell_price = Decimal("999.99")
        self.db.commit()
        self.assertEqual(get_history(self.db, result["product_ids"][0], "weekly", cutoff)["rows"], rows)

    def test_feature_arithmetic_target_exclusion_and_carry_forward(self):
        self.assertEqual(make_price_features([8, 10, 10, 12])[:2], [12, 10])
        self.assertAlmostEqual(make_price_features([8, 10, 10, 12])[2], 0.2)
        self.assertAlmostEqual(make_price_features([8, 10, 10, 12])[3], 0.2)
        _, rows = self.history()
        calls = []
        def capture(prices):
            calls.append(prices[:])
            return make_price_features(prices)
        with patch("services.forecast_xgboost.make_price_features", side_effect=capture):
            first = forecast_weekly(rows, 3, use_prices=True)
        training_rows = len(rows) - 8
        self.assertEqual(calls[0], [row["unit_price"] for row in rows[:8]])
        self.assertEqual(calls[training_rows + 1][-1], rows[-1]["unit_price"])
        self.assertEqual(calls[training_rows + 2][-2:], [rows[-1]["unit_price"]] * 2)
        self.assertEqual(first, forecast_weekly(rows, 3, use_prices=True))
        self.assertTrue(all(value >= 0 for value in first))

    def test_validation_and_multistep_test_never_use_held_out_price_actuals(self):
        _, rows = self.history()
        first = evaluate(rows, 8, "weekly", enable_price_model=True)
        changed = [dict(row) for row in rows]
        for row in changed[-8:]:
            row["unit_price"] = 999.0
        second = evaluate(changed, 8, "weekly", enable_price_model=True)
        self.assertIn("xgboost_price", first["comparison"])
        self.assertEqual(first["selected_model"], second["selected_model"])
        self.assertEqual(first["comparison"]["xgboost_price"]["validation"], second["comparison"]["xgboost_price"]["validation"])
        self.assertEqual([p["predicted"] for p in first["points"] if p["model_name"] == "xgboost_price" and p["split"] == "test"],
                         [p["predicted"] for p in second["points"] if p["model_name"] == "xgboost_price" and p["split"] == "test"])
        origins = lambda name: {(p["split"], p["origin"], p["target_period"], p["horizon_step"]) for p in first["points"] if p["model_name"] == name}
        self.assertEqual(origins("xgboost"), origins("xgboost_price"))

    def test_missing_price_excludes_variant_not_baselines_or_monthly(self):
        _, rows = self.history()
        rows[20]["unit_price"] = None
        weekly = evaluate(rows, 8, "weekly", enable_price_model=True)
        self.assertNotIn("xgboost_price", weekly["comparison"])
        self.assertEqual(weekly["candidate_status"]["xgboost_price"]["reason"], "missing_or_incomplete_price_history")
        self.assertIn("xgboost", weekly["comparison"])
        monthly = evaluate(rows, 6, "monthly", enable_price_model=True)
        self.assertNotIn("xgboost_price", monthly["comparison"])
        self.assertEqual(monthly["candidate_status"]["xgboost_price"]["reason"], "weekly_only")

    def test_price_import_does_not_enable_price_features_or_change_default_forecasts(self):
        result, rows = self.history()
        before = evaluate(rows, 8, "weekly")
        changed = [{**row, "unit_price": 999.0} for row in rows]
        self.assertEqual(evaluate(changed, 8, "weekly"), before)
        self.assertEqual(set(before["comparison"]), {"naive", "moving_average", "exponential_smoothing", "xgboost"})
        self.assertEqual(before["candidate_status"]["xgboost_price"]["reason"], "disabled_by_configuration")
        pid = result["product_ids"][0]
        run = generate_forecast_run(self.db, 1, 8, 6, [pid], date.fromisoformat(result["forecast_request"]["as_of_date"]))
        saved = self.db.scalar(select(ForecastRun).where(ForecastRun.run_id == run["run_id"]))
        self.assertFalse(saved.settings["price_features_enabled"])
        self.assertEqual(len(saved.settings["xgboost"]["features"]), 10)
        self.assertEqual(self.db.scalar(select(func.count(ForecastBacktestPoint.id)).where(
            ForecastBacktestPoint.run_ref_id == saved.id, ForecastBacktestPoint.granularity == "weekly")), 128)
        self.assertEqual(self.db.scalar(select(func.count(ForecastBacktestPoint.id)).where(
            ForecastBacktestPoint.run_ref_id == saved.id, ForecastBacktestPoint.model_name == "xgboost_price")), 0)

    def test_bad_prices_duplicates_and_changed_releases(self):
        original = self.load()
        for value in ("0", "-1", "NaN", "Infinity", "", "1.23456"):
            self.prices[0]["sell_price"] = value
            self.write()
            with self.assertRaisesRegex(ValueError, "sell_prices.csv"):
                self.load()
        self.prices[0]["sell_price"] = "10.25"
        self.prices.append(self.prices[0].copy())
        self.write()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.load()
        self.prices.pop()
        self.prices[0]["sell_price"] = "11.25"
        self.write()
        self.assertNotEqual(self.load()["version"], original["version"])
        self.prices.pop(0)
        self.write()
        with self.assertRaisesRegex(ValueError, "Missing price for positive sales"):
            self.load()

    def test_forced_price_winner_persists_evidence_and_price_api(self):
        result, _ = self.history()
        pid = result["product_ids"][0]
        def select_price(rows, horizon, granularity):
            evaluated = evaluate(rows, horizon, granularity, enable_price_model=True)
            if granularity == "weekly":
                evaluated["selected_model"] = "xgboost_price"
                evaluated["test_metrics"] = evaluated["comparison"]["xgboost_price"]["test"]["overall"]
            return evaluated
        with patch("services.forecast_engine.evaluate", side_effect=select_price):
            run = generate_forecast_run(self.db, 1, 8, 6, [pid], date.fromisoformat(result["forecast_request"]["as_of_date"]))
        weekly = list_forecast_accuracy(self.db, "weekly", run["run_id"])["items"][0]
        self.assertEqual(weekly["selected_model"], "xgboost_price")
        self.assertIn("unit_price", weekly["details"]["history"][0])
        self.assertEqual(len(weekly["details"]["comparison"]), 5)
        self.db.add(User(id=1, username="price-reader", email="price@example.invalid", password_hash="unused", role="admin", is_active=True))
        self.db.commit()
        app = FastAPI()
        app.include_router(router)
        # Price endpoint authorization is exercised by the existing auth dependency.
        from utils.security.bearer import require_auth
        app.dependency_overrides[require_auth] = lambda: {"sub": "1", "role": "admin"}
        app.dependency_overrides[get_db] = lambda: self.db
        with TestClient(app) as client:
            response = client.get("/forecast/price-history", params={"product_id": pid, "limit": 1})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["total"], len(self.prices))
            self.assertEqual(response.json()["items"][0]["sell_price"], "10.2500")
            self.assertFalse(response.json()["used_in_forecast_models"])
            self.assertIsNotNone(response.json()["catalog_price_week_end"])
            self.assertEqual(client.get("/forecast/price-history", params={"product_id": 999999}).status_code, 404)
            self.assertEqual(client.get("/forecast/price-history", params={"product_id": pid, "offset": len(self.prices)}).json()["items"], [])

    def test_price_migration_preserves_sales_and_downgrades(self):
        path = Path(__file__).resolve().parents[1] / "app/migrations/versions/d3d12eabc907_m5_prices.py"
        spec = importlib.util.spec_from_file_location("m5_price_migration", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        pid = self.product().id
        self.db.add(DailyDemand(product_id=pid, day=self.start, quantity=10))
        self.db.commit()
        self.db.close()
        with self.engine.begin() as connection:
            M5Price.__table__.drop(connection)
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                self.assertEqual(connection.execute(select(DailyDemand.quantity)).scalar(), 10)
                migration.downgrade()
                self.assertEqual(connection.execute(select(DailyDemand.quantity)).scalar(), 10)
        output = StringIO()
        with Operations.context(MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output})):
            migration.upgrade()
        self.assertIn("CREATE TABLE m5_prices", output.getvalue())
