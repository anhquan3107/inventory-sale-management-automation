"""Feature arithmetic, chronological isolation, and real XGBoost integration tests."""
import sys
from datetime import date, timedelta
from math import isfinite
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from services.forecast_features import FEATURE_NAMES, make_features, training_examples
from services.forecast_evaluation import evaluate, predict
from services.forecast_xgboost import MIN_HISTORY, forecast_weekly
from test_forecast_dss import DatabaseFixture
from services.forecast_engine import list_forecast_accuracy
from database.dependencies import get_db
from models.inventory import Inventory
from models.user import User
from routers.decisions import router as decisions_router
from routers.forecast import router as forecast_router
from utils.security.bearer import require_auth
from utils.scripts.seed_demo_sales import seed_demo_sales


def weekly_history(count=80):
    return [{"period_start": date(2024, 1, 1) + timedelta(weeks=i),
             "quantity": float(20 + (i % 13) * 3)} for i in range(count)]


class FeatureTests(unittest.TestCase):
    def test_feature_values_and_label_alignment(self):
        history = weekly_history(10)
        for i, row in enumerate(history):
            row["quantity"] = float(i + 1)
        features, labels = training_examples(history)
        self.assertEqual(labels, [9, 10])
        first = dict(zip(FEATURE_NAMES, features[0]))
        self.assertEqual([first[k] for k in ("lag_1", "lag_2", "lag_4", "lag_8")], [8, 7, 5, 1])
        self.assertEqual(first["mean_4"], 6.5)
        self.assertEqual(first["mean_8"], 4.5)
        self.assertEqual(first["target_month"], history[8]["period_start"].month)
        history[8]["quantity"] = 99999
        changed, changed_labels = training_examples(history)
        self.assertEqual(changed[0], features[0])  # Target cannot appear in its own inputs.
        self.assertEqual(changed_labels[0], 99999)
        self.assertNotEqual(changed[1], features[1])  # It is known by the next historical week.

    def test_invalid_history_is_rejected(self):
        with self.assertRaises(ValueError):
            make_features([1] * 7, date(2026, 1, 5))
        for value in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                make_features([1] * 7 + [value], date(2026, 1, 5))
        rows = weekly_history()
        rows[5]["period_start"] += timedelta(days=1)
        with self.assertRaisesRegex(ValueError, "Monday"):
            training_examples(rows)
        rows = weekly_history()
        del rows[5]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            training_examples(rows)


class XGBoostTests(unittest.TestCase):
    def test_real_training_is_repeatable_and_nonnegative(self):
        rows = weekly_history()
        first = forecast_weekly(rows, 8)
        self.assertEqual(first, forecast_weekly(rows, 8))
        self.assertEqual(len(first), 8)
        self.assertTrue(all(isfinite(v) and v >= 0 for v in first))
        with self.assertRaisesRegex(ValueError, "date"):
            predict([r["quantity"] for r in rows], 8, "xgboost")
        with self.assertRaises(ValueError):
            forecast_weekly(rows[:MIN_HISTORY - 1], 8)

    def test_recursive_steps_use_predictions_and_advance_calendar(self):
        rows = weekly_history()
        rows[-1]["period_start"] = date(2025, 12, 29)
        for i in range(len(rows) - 1):
            rows[i]["period_start"] = rows[-1]["period_start"] - timedelta(weeks=len(rows) - 1 - i)
        captured = []
        def features(past, target):
            captured.append((past[:], target))
            return make_features(past, target)
        with patch("services.forecast_xgboost.make_features", side_effect=features):
            forecasts = forecast_weekly(rows, 3)
        self.assertEqual(len(captured), 3)
        self.assertEqual(captured[1][0][-1], forecasts[0])
        self.assertEqual(captured[2][0][-2:], forecasts[:2])
        self.assertEqual(captured[0][1], date(2026, 1, 5))
        self.assertEqual(captured[1][1], date(2026, 1, 12))

    def test_validation_does_not_change_when_final_actuals_change(self):
        rows = weekly_history()
        original = evaluate(rows, 8, "weekly")
        changed = [dict(row) for row in rows]
        for row in changed[-8:]:
            row["quantity"] = 10000.0
        altered = evaluate(changed, 8, "weekly")
        self.assertTrue(original["candidate_status"]["xgboost"]["eligible"])
        self.assertEqual(original["selected_model"], altered["selected_model"])
        self.assertEqual(original["comparison"]["xgboost"]["validation"],
                         altered["comparison"]["xgboost"]["validation"])
        old_test = [p["predicted"] for p in original["points"] if p["split"] == "test" and p["model_name"] == "xgboost"]
        new_test = [p["predicted"] for p in altered["points"] if p["split"] == "test" and p["model_name"] == "xgboost"]
        self.assertEqual(old_test, new_test)  # No actual inside the eight-week test entered the model.
        self.assertNotEqual(original["comparison"]["xgboost"]["test"], altered["comparison"]["xgboost"]["test"])

    def test_candidates_share_origins_and_monthly_is_unchanged(self):
        result = evaluate(weekly_history(), 8, "weekly")
        baseline = {(p["split"], p["origin"], p["target_period"], p["horizon_step"])
                    for p in result["points"] if p["model_name"] == "naive"}
        xgb = {(p["split"], p["origin"], p["target_period"], p["horizon_step"])
               for p in result["points"] if p["model_name"] == "xgboost"}
        self.assertEqual(baseline, xgb)
        self.assertEqual(len(xgb), 32)
        short = evaluate(weekly_history(52), 8, "weekly")
        self.assertNotIn("xgboost", short["comparison"])
        self.assertFalse(short["candidate_status"]["xgboost"]["eligible"])
        monthly = evaluate(weekly_history(), 6, "monthly")
        self.assertNotIn("xgboost", monthly["comparison"])
        self.assertEqual(monthly["candidate_status"]["xgboost"]["reason"], "weekly_only")


class XGBoostPersistenceTests(DatabaseFixture):
    def test_forced_xgboost_winner_refits_saves_and_drives_dss(self):
        seeded = seed_demo_sales(self.db, days=728)
        pid = seeded["product_ids"][0]
        stock = self.db.scalar(select(Inventory).where(Inventory.product_id == pid))
        stock_before = stock.quantity_on_hand
        self.db.add(User(id=1, username="xgb-admin", email="xgb@example.invalid", password_hash="unused",
                         role="admin", is_active=True))
        self.db.commit()
        app = FastAPI()
        app.include_router(forecast_router)
        app.include_router(decisions_router)
        app.dependency_overrides[require_auth] = lambda: {"sub": "1", "role": "admin"}
        def session():
            try:
                yield self.db
            finally:
                self.db.rollback()
        app.dependency_overrides[get_db] = session
        client = TestClient(app)
        self.addCleanup(client.close)
        real_evaluate = evaluate
        def choose_xgb(rows, horizon, granularity):
            result = real_evaluate(rows, horizon, granularity)
            if granularity == "weekly":
                result["selected_model"] = "xgboost"
                result["test_metrics"] = result["comparison"]["xgboost"]["test"]["overall"]
            return result
        # Force only selection to exercise this path even when a baseline wins naturally.
        with patch("services.forecast_engine.evaluate", side_effect=choose_xgb):
            response = client.post("/forecast/generate", json={"weekly_horizon": 8, "monthly_horizon": 6,
                                   "product_ids": [pid], "as_of_date": "2026-11-16"})
        self.assertEqual(response.status_code, 200, response.text)
        run = response.json()
        result = list_forecast_accuracy(self.db, "weekly", run["run_id"])["items"][0]
        self.assertEqual(result["selected_model"], "xgboost")
        self.assertIn("xgboost", result["details"]["comparison"])
        forecast = client.get("/decisions/weekly-forecast", params={"product_id": pid, "run_id": run["run_id"]})
        self.assertEqual(forecast.status_code, 200, forecast.text)
        self.assertIsNone(forecast.json()["eligibility"]["reason"])
        self.assertEqual(forecast.json()["accuracy"]["selected_model"], "xgboost")
        response = client.post("/decisions/generate", json={
            "request_key": "xgb-dss", "run_id": run["run_id"], "product_id": pid,
            "mode": "simulation", "simulated_on_hand": 5, "simulated_receipts": []})
        self.assertEqual(response.status_code, 200, response.text)
        recommendation = response.json()
        self.assertEqual(recommendation["snapshot"]["model"], "xgboost")
        self.assertEqual(len(recommendation["snapshot"]["forecast"]), 8)
        response = client.get("/decisions/exceptions", params={"run_id": run["run_id"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"][0]["classification"], "shortage_within_lead_time")
        path = f"/decisions/recommendations/{recommendation['id']}"
        reviewed = client.patch(path, json={"action": "approved"})
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(reviewed.json()["status"], "approved")
        saved = client.get(path).json()
        self.assertEqual(saved["snapshot"], recommendation["snapshot"])
        self.assertEqual(saved["decision"]["quantity"], recommendation["suggested_quantity"])
        self.assertEqual(client.patch(path, json={"action": "approved"}).status_code, 409)
        self.assertEqual(self.db.get(Inventory, stock.id).quantity_on_hand, stock_before)


if __name__ == "__main__":
    unittest.main()
