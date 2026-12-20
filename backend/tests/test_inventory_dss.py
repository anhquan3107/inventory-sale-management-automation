from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import unittest

from test_forecast_dss import DatabaseFixture

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from database.dependencies import get_db
from models.forecast_accuracy import ForecastAccuracy
from models.forecast_evidence import ForecastCoverage
from models.forecast_prediction import ForecastPrediction
from models.forecast_run import ForecastRun
from models.inventory import Inventory
from models.inventory_log import InventoryLog
from models.product import Product
from models.replenishment import InventoryRecommendation, RecommendationDecision
from models.user import User
from routers.decisions import router
from services.m5_stock import M5_STOCK_DATE
from services.recommendation_diagnostics import diagnose_recommendation
from services.replenishment import calculate_replenishment, generate_recommendation, put_policy, review_recommendation
from utils.security.bearer import require_auth


REVIEW_DATE = date(2026, 11, 16)
DEMAND = Decimal("65.89")
POLICY = {"lead_time_weeks": 2, "review_interval_weeks": 1, "safety_stock": 20,
          "minimum_order_quantity": 0, "pack_size": 12}


def add_forecast(db, run, product_id, status="evaluated", weeks=3):
    db.add(ForecastAccuracy(run_ref_id=run.id, product_id=product_id, granularity="weekly",
                            selected_model="naive", training_points=30, details={"status": status}))
    if status == "evaluated":
        for index in range(weeks):
            period = run.as_of_date + timedelta(weeks=index)
            db.add(ForecastPrediction(run_ref_id=run.id, product_id=product_id, granularity="weekly",
                                      horizon_step=index + 1, selected_model="naive", period_start=period,
                                      period_end=period + timedelta(days=6), predicted_quantity=DEMAND))


def add_run(db, run_id, product_ids=None, review_date=REVIEW_DATE, version="baseline-v2"):
    settings = {"version": version}
    if product_ids is not None:
        settings["product_ids"] = product_ids
    run = ForecastRun(run_id=run_id, as_of_date=review_date, weekly_horizon=3,
                      monthly_horizon=1, total_products=len(product_ids or []), settings=settings)
    db.add(run)
    db.flush()
    return run


def request_for(run_id, product_id, key="simulation-1", on_hand=50, receipts=()):
    return {"request_key": key, "run_id": run_id, "product_id": product_id, "mode": "simulation",
            "simulated_on_hand": on_hand, "simulated_receipts": list(receipts), "confirms_no_incoming_orders": False}


class ShortageTests(unittest.TestCase):
    def analyze(self, on_hand, receipts=(), demand=DEMAND, policy=POLICY):
        protection = policy["lead_time_weeks"] + policy["review_interval_weeks"]
        periods = [REVIEW_DATE + timedelta(weeks=index) for index in range(protection)]
        result = calculate_replenishment([demand] * protection, on_hand, list(receipts), policy)
        return result, diagnose_recommendation(result, periods, policy["lead_time_weeks"])

    def test_earlier_receipt_delays_shortage_without_changing_order(self):
        result, diagnostic = self.analyze(50, [{"arrival_week": 2, "quantity": 20}])
        self.assertEqual(result["target_stock"], "217.67")
        self.assertEqual(result["inventory_position"], 70)
        self.assertEqual(result["suggested_quantity"], 156)
        self.assertEqual(result["projected_week_end_stock"], ["-15.89", "-61.78", "-127.67"])
        self.assertEqual(diagnostic["first_shortage_step"], 1)
        self.assertEqual(diagnostic["first_shortage_period_start"], "2026-11-16")
        self.assertEqual(diagnostic["first_shortage_quantity"], "15.89")
        self.assertEqual(diagnostic["maximum_projected_deficit"], "127.67")
        self.assertTrue(diagnostic["shortage_during_lead_time"])
        result, diagnostic = self.analyze(50, [{"arrival_week": 1, "quantity": 20}])
        self.assertEqual(result["suggested_quantity"], 156)
        self.assertEqual(diagnostic["first_shortage_step"], 2)

    def test_exactly_zero_is_not_a_shortage(self):
        policy = {**POLICY, "lead_time_weeks": 1}
        _, diagnostic = self.analyze(10, demand=Decimal(10), policy=policy)
        self.assertEqual(diagnostic["first_shortage_step"], 2)
        self.assertFalse(diagnostic["shortage_during_lead_time"])
        _, diagnostic = self.analyze(20, demand=Decimal(10), policy=policy)
        self.assertIsNone(diagnostic["first_shortage_step"])
        self.assertIsNone(diagnostic["first_shortage_period_start"])
        self.assertIsNone(diagnostic["first_shortage_quantity"])
        self.assertEqual(diagnostic["maximum_projected_deficit"], "0")

    def test_excess_threshold_does_not_hide_urgent_shortage(self):
        for on_hand in (300, 400):
            result, diagnostic = self.analyze(on_hand)
            self.assertEqual(result["suggested_quantity"], 0)
            self.assertFalse(diagnostic["excess_stock_review"])
        result, diagnostic = self.analyze(500)
        self.assertEqual(result["suggested_quantity"], 0)
        self.assertTrue(diagnostic["excess_stock_review"])
        self.assertEqual(diagnostic["excess_stock_threshold"], "435.34")
        self.assertEqual(diagnostic["excess_above_review_threshold"], "64.66")

        result, diagnostic = self.analyze(0, [{"arrival_week": 4, "quantity": 500}])
        self.assertEqual(result["suggested_quantity"], 0)
        self.assertTrue(diagnostic["excess_stock_review"])
        self.assertTrue(diagnostic["shortage_during_lead_time"])
        self.assertEqual(diagnostic["first_shortage_quantity"], "65.89")

    def test_zero_target_uses_a_separate_flag_and_threshold_is_strict(self):
        _, diagnostic = self.analyze(10, demand=Decimal(0), policy={**POLICY, "safety_stock": 0})
        self.assertTrue(diagnostic["zero_demand_stock_review"])
        self.assertFalse(diagnostic["excess_stock_review"])
        self.assertIsNone(diagnostic["excess_stock_threshold"])
        _, diagnostic = self.analyze(100, demand=Decimal(10))
        self.assertFalse(diagnostic["excess_stock_review"])
        self.assertEqual(diagnostic["excess_above_review_threshold"], "0")


class RecommendationFlowTests(DatabaseFixture):
    def test_one_product_snapshot_retries_and_final_review(self):
        product_id = self.product().id
        run = add_run(self.db, "dss-sku-run", [product_id])
        add_forecast(self.db, run, product_id)
        self.db.add(Inventory(product_id=product_id, quantity_on_hand=90))
        self.db.commit()
        put_policy(self.db, product_id, POLICY)
        payload = request_for(run.run_id, product_id, receipts=[{"arrival_week": 2, "quantity": 20}])

        recommendation = generate_recommendation(self.db, payload, 1)
        recommendation_id = recommendation["id"]
        self.assertEqual(recommendation["status"], "pending")
        self.assertEqual(recommendation["snapshot"]["diagnostics"]["first_shortage_quantity"], "15.89")
        estimate = recommendation["snapshot"]["financial_impact"]
        self.assertEqual(estimate["order_cost"], "312.00")
        self.assertEqual(estimate["revenue_at_risk"], "31.78")
        self.assertEqual(estimate["excess_stock_value"], "0.00")
        self.db.get(Product, product_id).unit_price = Decimal("3.00")
        self.db.commit()
        self.assertEqual(generate_recommendation(self.db, payload, 1)["id"], recommendation_id)
        with self.assertRaisesRegex(ValueError, "different inputs"):
            generate_recommendation(self.db, {**payload, "simulated_on_hand": 51}, 1)

        decision = review_recommendation(self.db, recommendation_id, {"action": "approved"}, 1)
        self.assertEqual(decision["status"], "approved")
        self.assertEqual(decision["decision"]["quantity"], 156)
        self.assertEqual(decision["snapshot"], recommendation["snapshot"])
        with self.assertRaisesRegex(ValueError, "already been reviewed"):
            review_recommendation(self.db, recommendation_id, {"action": "approved"}, 1)
        self.assertEqual(self.db.query(Inventory).filter_by(product_id=product_id).one().quantity_on_hand, 90)
        self.assertEqual(self.db.get(InventoryRecommendation, recommendation_id).snapshot, recommendation["snapshot"])


class ExceptionApiTests(DatabaseFixture):
    def setUp(self):
        super().setUp()
        app = FastAPI()
        app.include_router(router)
        self.claims = {"sub": "1", "role": "admin"}
        app.dependency_overrides[require_auth] = lambda: self.claims

        def session():
            try:
                yield self.db
            finally:
                self.db.rollback()

        app.dependency_overrides[get_db] = session
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.db.add(User(id=1, username="dss-admin", email="dss@example.invalid", password_hash="unused",
                         role="admin", is_active=True))
        self.db.commit()

    def products(self, *skus):
        self.db.add_all(Product(sku=sku, name=sku, unit_price=2, is_active=True) for sku in skus)
        self.db.flush()
        return {product.sku: product.id for product in self.db.scalars(select(Product))}

    def generate(self, run_id, product_id, key, on_hand=50, receipts=()):
        response = self.client.post("/decisions/generate", json=request_for(run_id, product_id, key, on_hand, receipts))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def exceptions(self, run_id, **params):
        response = self.client.get("/decisions/exceptions", params={"run_id": run_id, **params})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_m5_policy_edit_applies_weekly_rmse_to_safety_stock_on_same_run(self):
        pid = self.product().id
        self.db.add(ForecastCoverage(product_id=pid, observed_from=date(2011, 1, 29),
            observed_through=date(2016, 5, 22), source="m5", dataset_version="m5-test",
            configuration={"store_id": "CA_1"}))
        self.db.add(InventoryLog(product_id=pid, change_quantity=-1, quantity_before=31,
            quantity_after=30, log_type="M5_REPLAY", log_date=datetime(2016, 5, 15, tzinfo=timezone.utc)))
        run = add_run(self.db, "service-level-run", [pid], review_date=M5_STOCK_DATE)
        add_forecast(self.db, run, pid)
        self.db.commit()
        put_policy(self.db, pid, POLICY)
        request = {"product_id": pid, "run_id": run.run_id, "request_key": f"m5-batch:{run.run_id}:{pid}"}
        original = self.client.post("/decisions/generate", json=request)
        self.assertEqual(original.status_code, 200, original.text)
        self.assertEqual(original.json()["snapshot"]["safety_stock"], {"mode": "fixed", "units": 20})

        saved = self.client.put(f"/decisions/policies/{pid}", json={**POLICY, "service_level": 95})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["service_level"], 95)
        missing = self.client.post("/decisions/generate", json=request)
        self.assertEqual(missing.status_code, 409)
        self.assertIn("requires weekly test RMSE", missing.json()["detail"])
        accuracy = self.db.scalar(select(ForecastAccuracy).where(ForecastAccuracy.run_ref_id == run.id))
        accuracy.rmse = Decimal("10")
        self.db.commit()
        preview = self.client.get("/decisions/weekly-forecast", params={"product_id": pid, "run_id": run.run_id})
        self.assertEqual(preview.json()["safety_stock"]["units"], 29)
        changed = self.client.post("/decisions/generate", json=request)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertNotEqual(changed.json()["id"], original.json()["id"])
        self.assertEqual(changed.json()["snapshot"]["policy"]["safety_stock"], 20)
        self.assertEqual(changed.json()["snapshot"]["safety_stock"]["units"], 29)
        self.assertEqual(changed.json()["snapshot"]["result"]["target_stock"], "226.67")
        self.assertEqual(changed.json()["suggested_quantity"], 204)
        self.assertEqual(self.client.post("/decisions/generate", json=request).json()["id"], changed.json()["id"])

    def test_supported_versions_generate_classify_and_review(self):
        product_id = self.product().id
        self.db.add(Inventory(product_id=product_id, quantity_on_hand=90))
        self.db.commit()
        put_policy(self.db, product_id, POLICY)
        for version in ("baseline-v2", "forecast-v3"):
            with self.subTest(version=version):
                run = add_run(self.db, version, [product_id], version=version)
                add_forecast(self.db, run, product_id)
                self.db.commit()
                forecast = self.client.get("/decisions/weekly-forecast", params={
                    "run_id": version, "product_id": product_id,
                })
                self.assertEqual(forecast.status_code, 200, forecast.text)
                self.assertIsNone(forecast.json()["eligibility"]["reason"])
                self.assertEqual(self.exceptions(version)["items"][0]["classification"], "not_generated")
                recommendation = self.generate(version, product_id, f"{version}-recommendation")
                self.assertEqual(self.exceptions(version)["items"][0]["classification"], "shortage_within_lead_time")
                path = f"/decisions/recommendations/{recommendation['id']}"
                response = self.client.patch(path, json={"action": "approved"})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(self.exceptions(version)["items"][0]["review_status"], "approved")
                self.assertEqual(self.client.get(path).json()["snapshot"], recommendation["snapshot"])
        stock = self.db.scalar(select(Inventory).where(Inventory.product_id == product_id))
        self.assertEqual(stock.quantity_on_hand, 90)

    def test_manager_inbox_filters_priority_pagination_and_access(self):
        ids = self.products("Coffee", "Tea")
        run = add_run(self.db, "inbox-run", list(ids.values()), version="forecast-v3")
        for product_id in ids.values():
            add_forecast(self.db, run, product_id)
        self.db.commit()
        for product_id in ids.values():
            put_policy(self.db, product_id, POLICY)
        urgent = self.generate(run.run_id, ids["Coffee"], "inbox-urgent", 0)
        clear = self.generate(run.run_id, ids["Tea"], "inbox-clear", 300)
        # Legacy operational records appear in the unified inbox and remain filterable by older clients.
        self.db.add(InventoryRecommendation(run_ref_id=run.id, product_id=ids["Tea"], request_key="inbox-live",
                    snapshot={**clear["snapshot"], "mode": "live"}, suggested_quantity=0,
                    action="no_action", status="pending", created_by_user_id=1))
        newer = add_run(self.db, "newer-inbox-run", [ids["Tea"]], review_date=REVIEW_DATE + timedelta(weeks=1))
        add_forecast(self.db, newer, ids["Tea"])
        self.db.commit()
        self.generate(newer.run_id, ids["Tea"], "inbox-newer", 300)
        response = self.client.get("/decisions/inbox")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["run_id"] for item in response.json()["items"]], [newer.run_id, run.run_id, run.run_id, run.run_id])
        response = self.client.get("/decisions/inbox", params={"run_id": run.run_id})
        self.assertEqual(response.json()["total"], 3)
        self.assertEqual(response.json()["items"][0]["review_date"], REVIEW_DATE.isoformat())
        response = self.client.get("/decisions/inbox", params={"mode": "simulation", "run_id": run.run_id, "status": "pending", "limit": 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 2)
        self.assertEqual(response.json()["items"][0]["id"], urgent["id"])
        self.assertEqual(response.json()["items"][0]["product_name"], "Coffee")
        response = self.client.get("/decisions/inbox", params={"mode": "simulation", "run_id": run.run_id, "offset": 1, "limit": 1})
        self.assertEqual(response.json()["items"][0]["id"], clear["id"])
        response = self.client.get("/decisions/inbox", params={"mode": "simulation", "search": "COFF"})
        self.assertEqual(response.json()["total"], 1)
        response = self.client.get("/decisions/inbox", params={"mode": "simulation", "search": "%"})
        self.assertEqual(response.json()["total"], 0)
        for direction, expected in (("asc", [urgent["id"], clear["id"]]),
                                    ("desc", [clear["id"], urgent["id"]])):
            for offset, recommendation_id in enumerate(expected):
                response = self.client.get("/decisions/inbox", params={
                    "mode": "simulation", "run_id": run.run_id, "sort_product": direction,
                    "limit": 1, "offset": offset,
                })
                self.assertEqual(response.json()["items"][0]["id"], recommendation_id)
        response = self.client.get("/decisions/inbox", params={
            "mode": "simulation", "run_id": run.run_id, "sort_by": "quantity", "limit": 1,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"][0]["id"], clear["id"])
        self.client.patch(f"/decisions/recommendations/{urgent['id']}", json={"action": "approved"})
        response = self.client.get("/decisions/inbox", params={"mode": "simulation", "status": "approved"})
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(response.json()["items"][0]["status"], "approved")
        archived = self.db.get(InventoryRecommendation, clear["id"])
        archived.snapshot = {**archived.snapshot, "archived": True}
        self.db.commit()
        remaining_ids = [item["id"] for item in self.client.get("/decisions/inbox").json()["items"]]
        self.assertNotIn(clear["id"], remaining_ids)
        self.assertEqual(self.client.get(f"/decisions/recommendations/{clear['id']}").status_code, 200)
        self.assertEqual(self.client.get("/decisions/inbox", params={"mode": "invalid"}).status_code, 422)
        self.claims["role"] = "staff"
        self.assertEqual(self.client.get("/decisions/inbox").status_code, 403)

    def test_batch_report_selects_complete_batches_by_review_date_and_includes_saved_reviews(self):
        product_id = self.product().id
        older_date = REVIEW_DATE - timedelta(weeks=1)
        current = add_run(self.db, "report-current")
        older = add_run(self.db, "report-older", review_date=None)
        outside = add_run(self.db, "report-outside", review_date=REVIEW_DATE + timedelta(weeks=1))
        running = add_run(self.db, "report-running", review_date=REVIEW_DATE)
        running.status = "running"
        add_forecast(self.db, current, product_id)
        self.db.commit()
        put_policy(self.db, product_id, POLICY)
        approved = self.generate(current.run_id, product_id, "report-approved", 0)
        response = self.client.patch(f"/decisions/recommendations/{approved['id']}", json={
            "action": "approved", "reason": "Confirmed with the stock count.",
        })
        self.assertEqual(response.status_code, 200, response.text)
        snapshot = approved["snapshot"]
        pending = [(current.id, f"report-pending-{index}", {}) for index in range(100)]
        pending.extend([
            (current.id, "report-archived", {"archived": True}),
            (older.id, "report-legacy", {"decision_date": older_date.isoformat()}),
            (outside.id, "report-outside", {}),
            (running.id, "report-running", {}),
        ])
        self.db.add_all([
            InventoryRecommendation(run_ref_id=run_ref_id, product_id=product_id, request_key=key,
                                    snapshot={**snapshot, **snapshot_changes}, suggested_quantity=12,
                                    action="reorder", status="pending", created_by_user_id=1)
            for run_ref_id, key, snapshot_changes in pending
        ])
        self.db.commit()

        path = "/decisions/batch-report"
        date_range = {"from_date": older_date.isoformat(), "to_date": REVIEW_DATE.isoformat()}
        catalog = self.client.get(f"{path}/batches", params=date_range)
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertEqual(catalog.json(), [
            {"id": current.id, "run_id": current.run_id, "review_date": REVIEW_DATE.isoformat()},
            {"id": older.id, "run_id": older.run_id, "review_date": older_date.isoformat()},
        ])
        response = self.client.get(path, params=date_range)
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual([batch["run_id"] for batch in report], [current.run_id, older.run_id])
        first = report[0]
        self.assertEqual(len(first["items"]), 101)
        self.assertEqual(first["counts"], {"pending": 100, "approved": 1, "modified": 0, "rejected": 0})
        item = next(item for item in first["items"] if item["id"] == approved["id"])
        self.assertEqual(item["decision"]["reason"], "Confirmed with the stock count.")
        self.assertEqual(item["priority"], "urgent_shortage")
        self.assertEqual(item["snapshot"]["forecast"], snapshot["forecast"])
        self.assertEqual(item["snapshot"]["diagnostics"]["status"], "available")
        self.assertEqual(self.client.get(path, params={"run_id": current.run_id}).json(), [first])
        self.assertEqual(self.client.get(path, params={"run_id": running.run_id}).json(), [])
        self.assertEqual(self.db.scalar(select(func.count(RecommendationDecision.id))), 1)

    def test_batch_report_validates_scope_and_requires_manager_access(self):
        path = "/decisions/batch-report"
        for params in (
            {},
            {"from_date": "2026-11-16"},
            {"from_date": "2026-11-16", "to_date": "2026-11-09"},
            {"run_id": "   "},
            {"run_id": "some-run", "from_date": "2026-11-16", "to_date": "2026-11-16"},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(path, params=params).status_code, 422)
        self.claims["role"] = "staff"
        self.assertEqual(self.client.get(path, params={"run_id": "some-run"}).status_code, 403)
        self.assertEqual(self.client.get(f"{path}/batches").status_code, 403)

    def test_unsupported_versions_and_review_dates_remain_blocked(self):
        product_id = self.product().id
        run = add_run(self.db, "unsupported-run", [product_id])
        add_forecast(self.db, run, product_id)
        self.db.commit()
        put_policy(self.db, product_id, POLICY)
        cases = [(None, REVIEW_DATE), ({}, REVIEW_DATE),
                 ({"version": "baseline-v1"}, REVIEW_DATE),
                 ({"version": "forecast-v99"}, REVIEW_DATE),
                 ({"version": "forecast-v3"}, None),
                 ({"version": "forecast-v3"}, REVIEW_DATE + timedelta(days=1))]
        for settings, cutoff in cases:
            with self.subTest(settings=settings, cutoff=cutoff):
                run.settings, run.as_of_date = settings, cutoff
                self.db.commit()
                forecast = self.client.get("/decisions/weekly-forecast", params={
                    "run_id": run.run_id, "product_id": product_id,
                })
                self.assertEqual(forecast.status_code, 200, forecast.text)
                self.assertIsNotNone(forecast.json()["eligibility"]["reason"])
                response = self.client.post("/decisions/generate", json=request_for(run.run_id, product_id))
                self.assertEqual(response.status_code, 409, response.text)
                item = self.exceptions(run.run_id)["items"][0]
                self.assertEqual(item["classification"], "insufficient_evidence")
                self.assertIsNone(item["suggested_quantity"])
        self.assertEqual(self.db.scalar(select(func.count(InventoryRecommendation.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(RecommendationDecision.id))), 0)

    def test_priority_snapshot_modes_latest_before_review_filter_and_totals(self):
        ids = self.products("urgent", "later", "planned", "excess", "clear", "no-data", "waiting", "short", "gap", "outside")
        run = add_run(self.db, "exceptions-run", [value for sku, value in ids.items() if sku != "outside"])
        for sku, product_id in ids.items():
            if sku != "gap":
                add_forecast(self.db, run, product_id, "coverage_ends_before_cutoff" if sku == "no-data" else "evaluated",
                             weeks=2 if sku == "short" else 3)
        add_forecast(self.db, run, ids["gap"])
        self.db.flush()
        gap_week = self.db.scalar(select(ForecastPrediction).where(ForecastPrediction.product_id == ids["gap"],
                                                                  ForecastPrediction.horizon_step == 2))
        gap_week.horizon_step = 4
        run_ref = run.id
        self.db.commit()
        for sku in ("urgent", "later", "planned", "excess", "clear", "short", "gap", "outside"):
            put_policy(self.db, ids[sku], POLICY)
        self.generate("exceptions-run", ids["urgent"], "old-pending")
        latest = self.generate("exceptions-run", ids["urgent"], "late-supply", 0, [{"arrival_week": 4, "quantity": 500}])
        self.generate("exceptions-run", ids["later"], "later", 140)
        self.generate("exceptions-run", ids["planned"], "planned", 200)
        self.generate("exceptions-run", ids["excess"], "excess", 500)
        self.generate("exceptions-run", ids["clear"], "clear", 300)
        self.generate("exceptions-run", ids["outside"], "outside", 0)
        response = self.client.patch(f"/decisions/recommendations/{latest['id']}", json={"action": "approved"})
        self.assertEqual(response.status_code, 200, response.text)

        # Represent an existing live snapshot for the historical run without bypassing the live generation guard.
        self.db.add(InventoryRecommendation(run_ref_id=run_ref, product_id=ids["urgent"], request_key="live-fixture",
                    snapshot={**latest["snapshot"], "mode": "live"}, suggested_quantity=0,
                    action="no_action", status="pending", created_by_user_id=1))
        self.db.commit()

        first_page = self.exceptions("exceptions-run", limit=2)
        self.assertEqual((first_page["total"], first_page["scope_total"], first_page["missing_recommendations"]), (9, 9, 4))
        self.assertEqual([item["classification"] for item in first_page["items"]],
                         ["shortage_within_lead_time", "shortage_after_lead_time"])
        urgent = first_page["items"][0]
        self.assertEqual((urgent["recommendation_id"], urgent["review_status"], urgent["suggested_quantity"]),
                         (latest["id"], "approved", 0))
        self.assertTrue(urgent["excess_stock_review"])
        self.assertEqual(urgent["first_shortage_period_start"], "2026-11-16")
        other_page = self.exceptions("exceptions-run", offset=2)
        self.assertEqual(other_page["total"], first_page["total"])
        self.assertEqual([item["classification"] for item in other_page["items"]], [
            "planned_replenishment", "excess_stock_review", "insufficient_evidence", "not_generated",
            "insufficient_evidence", "insufficient_evidence", "no_exception",
        ])
        for direction, expected in (("asc", ids["urgent"]), ("desc", ids["later"])):
            ordered = self.exceptions("exceptions-run", sort_by="shortage", sort_direction=direction, limit=1)
            self.assertEqual(ordered["items"][0]["product_id"], expected)
        missing_data = self.exceptions("exceptions-run", classification="insufficient_evidence")
        self.assertEqual(missing_data["total"], 3)
        self.assertIsNone(missing_data["items"][0]["suggested_quantity"])
        self.assertIsNone(missing_data["items"][0]["first_shortage_period_start"])
        pending = self.exceptions("exceptions-run", review_status="pending")
        self.assertEqual(pending["total"], 4)
        self.assertNotIn(ids["urgent"], [item["product_id"] for item in pending["items"]])
        live = self.exceptions("exceptions-run", mode="live")
        self.assertEqual(live["missing_recommendations"], 8)
        self.assertEqual(live["items"][0]["review_status"], "pending")

    def test_old_snapshots_are_derived_on_read_and_missing_inputs_are_unsupported(self):
        product_id = self.product().id
        run = add_run(self.db, "old-snapshot-run")
        add_forecast(self.db, run, product_id)
        self.db.commit()
        put_policy(self.db, product_id, POLICY)
        generated = self.generate("old-snapshot-run", product_id, "old-snapshot")
        row = self.db.get(InventoryRecommendation, generated["id"])
        path = f"/decisions/recommendations/{row.id}"
        old_snapshot = {key: value for key, value in row.snapshot.items() if key not in {"diagnostics", "financial_impact"}}
        row.snapshot = old_snapshot
        self.db.commit()

        restored = self.client.get(path).json()["snapshot"]
        self.assertEqual(restored["diagnostics"]["first_shortage_quantity"], "15.89")
        self.assertEqual(restored["financial_impact"]["price_source"], "current_catalog")
        self.assertEqual(restored["financial_impact"]["revenue_at_risk"], "31.78")
        self.assertNotIn("financial_impact", row.snapshot)
        self.assertEqual(self.exceptions("old-snapshot-run")["items"][0]["classification"], "shortage_within_lead_time")
        self.assertNotIn("diagnostics", row.snapshot)

        row.snapshot = {key: value for key, value in old_snapshot.items() if key != "forecast"}
        self.db.commit()
        unsupported = self.exceptions("old-snapshot-run")["items"][0]
        self.assertEqual(unsupported["classification"], "unsupported_snapshot")
        self.assertIsNone(unsupported["suggested_quantity"])
        self.assertEqual(self.client.get(path).json()["snapshot"]["diagnostics"]["status"], "unsupported_snapshot")
        self.assertEqual(self.client.patch(path, json={"action": "approved"}).status_code, 409)
        self.assertEqual(self.client.patch(path, json={"action": "rejected"}).status_code, 200)
        excess = self.generate("old-snapshot-run", product_id, "excess-stock", 300)["snapshot"]["financial_impact"]
        self.assertEqual(excess["order_cost"], "0.00")
        self.assertEqual(excess["revenue_at_risk"], "0.00")
        self.assertEqual(excess["excess_stock_value"], "164.66")

    def test_inactive_and_stale_recommendations_and_authorization(self):
        product_id = self.product().id
        run = add_run(self.db, "review-guard-run", [product_id])
        add_forecast(self.db, run, product_id)
        self.db.commit()
        put_policy(self.db, product_id, POLICY)
        stale = self.generate("review-guard-run", product_id, "stale-test")
        path = f"/decisions/recommendations/{stale['id']}"
        invalid = self.client.patch(path, json={"action": "modified", "quantity": 13, "reason": "one pack plus one"})
        self.assertEqual(invalid.status_code, 409)
        put_policy(self.db, product_id, {**POLICY, "safety_stock": 25})
        self.assertEqual(self.client.patch(path, json={"action": "approved"}).status_code, 409)
        self.db.get(Product, product_id).is_active = False
        self.db.commit()
        self.assertFalse(self.exceptions("review-guard-run")["items"][0]["product_active"])
        self.assertEqual(self.client.patch(path, json={"action": "modified", "quantity": 168, "reason": "one extra pack"}).status_code, 409)
        self.assertEqual(self.client.patch(path, json={"action": "rejected", "reason": "Review inputs"}).status_code, 200)
        self.assertEqual(self.client.patch(path, json={"action": "rejected"}).status_code, 409)
        self.assertEqual(self.db.scalar(select(func.count(RecommendationDecision.id))), 1)

        self.assertEqual(self.client.get("/decisions/exceptions").status_code, 422)
        self.assertEqual(self.client.get("/decisions/exceptions", params={"run_id": "missing"}).status_code, 404)
        self.claims["role"] = "staff"
        self.assertEqual(self.client.get("/decisions/exceptions", params={"run_id": "review-guard-run"}).status_code, 403)
        self.claims["role"] = "admin"
        self.db.get(User, 1).is_active = False
        self.db.commit()
        self.assertEqual(self.client.get("/decisions/exceptions", params={"run_id": "review-guard-run"}).status_code, 403)
