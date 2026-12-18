from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from models.forecast_run import ForecastRun
from models.inventory import Inventory
from models.product import Product
from models.replenishment import InventoryRecommendation, RecommendationDecision, ReplenishmentPolicy
from schemas.replenishment import DecisionAction, RecommendationPriority
from utils.table_sort import sort_column
from services.forecast_engine import resolve_run
from services.incoming_supply import incoming_orders, weekly_receipts
from services.m5_stock import M5_STOCK_DATE, is_m5_stock_product, saved_m5_stock
from services.safety_stock import safety_stock_estimate
from services.recommendation_diagnostics import DIAGNOSTICS_RULES_VERSION, diagnose_recommendation
from services.recommendation_financials import financial_impact
from services.replenishment_forecast import forecast_eligibility_issue, live_forecast_issue, load_weekly_evidence, weekly_run_issue


def calculate_replenishment(
    forecasts: list[Decimal],
    on_hand: int,
    receipts: list[dict],
    policy: dict,
) -> dict:
    lead = policy["lead_time_weeks"]
    protection = lead + policy["review_interval_weeks"]
    if len(forecasts) < protection:
        raise ValueError("Forecast does not cover lead time plus review interval")
    if on_hand < 0 or any(r["quantity"] <= 0 or r["arrival_week"] < 1 for r in receipts):
        raise ValueError("Invalid inventory inputs")
    incoming = sum(r["quantity"] for r in receipts)
    position = on_hand + incoming
    demand = sum(forecasts[:protection], Decimal(0))
    target = demand + policy["safety_stock"]
    shortage = max(Decimal(0), target - position)
    quantity = int(shortage.to_integral_value(rounding=ROUND_CEILING))
    if quantity:
        quantity = max(quantity, policy["minimum_order_quantity"])
        pack = policy["pack_size"]
        quantity = ((quantity + pack - 1) // pack) * pack
    # Receipts arrive at the start of their numbered week; new suggested orders are excluded.
    balance = Decimal(on_hand)
    projected = []
    for week in range(1, protection + 1):
        balance += sum(r["quantity"] for r in receipts if r["arrival_week"] == week)
        balance -= forecasts[week - 1]
        projected.append(str(balance))
    risk = any(Decimal(value) < 0 for value in projected)
    return {"inventory_position": position, "protection_weeks": protection,
            "lead_time_demand": str(sum(forecasts[:lead], Decimal(0))),
            "protection_demand": str(demand), "target_stock": str(target),
            "suggested_quantity": quantity, "action": "reorder" if quantity else "no_action",
            "stockout_risk": risk, "projected_week_end_stock": projected,
            "explanation": f"Weekly periodic review: target {target} minus inventory position {position}; "
                           f"order {quantity} after MOQ and pack rounding. "
                           "Stockout risk uses existing receipts only, not the suggested order."}


def policy_dict(policy):
    values = {c.name: getattr(policy, c.name) for c in ReplenishmentPolicy.__table__.columns}
    # Existing fixed-stock snapshots have no service_level field.
    if values["service_level"] is None:
        values.pop("service_level")
    return values


def put_policy(db: Session, product_id: int, values: dict):
    product = db.scalar(select(Product).where(Product.id == product_id).with_for_update())
    if product is None or not product.is_active:
        raise ValueError("Active product not found")
    row = db.get(ReplenishmentPolicy, product_id)
    if row is None:
        row = ReplenishmentPolicy(product_id=product_id, version=1, **values)
        db.add(row)
    elif any(getattr(row, k) != v for k, v in values.items()):
        for key, value in values.items():
            setattr(row, key, value)
        row.version += 1
    db.commit()
    return policy_dict(row)


def snapshot_diagnostics(snapshot: dict | None) -> dict:
    unsupported = {"rules_version": DIAGNOSTICS_RULES_VERSION, "status": "unsupported_snapshot"}
    if not isinstance(snapshot, dict):
        return unsupported
    saved = snapshot.get("diagnostics")
    if (isinstance(saved, dict) and saved.get("rules_version") == DIAGNOSTICS_RULES_VERSION
            and saved.get("status") == "available" and "excess_stock_threshold" in saved):
        return saved
    try:
        policy = snapshot["policy"]
        if "safety_stock" in snapshot:
            policy = {**policy, "safety_stock": snapshot["safety_stock"]["units"]}
        forecasts = snapshot["forecast"]
        periods = [date.fromisoformat(point["period_start"]) for point in forecasts]
        quantities = [Decimal(point["quantity"]) for point in forecasts]
        decision_date = date.fromisoformat(snapshot["decision_date"])
        if any(period != decision_date + timedelta(weeks=index) for index, period in enumerate(periods)):
            raise ValueError("Non-contiguous snapshot periods")
        if any(not quantity.is_finite() or quantity < 0 for quantity in quantities):
            raise ValueError("Invalid snapshot demand")
        if policy["lead_time_weeks"] < 1 or policy["review_interval_weeks"] < 1:
            raise ValueError("Invalid snapshot policy")
        receipts = snapshot.get("receipts", snapshot["request"]["simulated_receipts"])
        result = calculate_replenishment(quantities, snapshot["on_hand"], receipts, policy)
        return diagnose_recommendation(result, periods, policy["lead_time_weeks"])
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return unsupported


def get_weekly_forecast(db: Session, product_id: int, run_id: str | None) -> dict:
    run = resolve_run(db, run_id)
    product = db.get(Product, product_id)
    policy = db.get(ReplenishmentPolicy, product_id)
    accuracy, predictions = load_weekly_evidence(db, run.id, product_id)
    reason = ("Active product not found" if product is None or not product.is_active
              else forecast_eligibility_issue(run, accuracy, predictions, policy))
    return {
        "run_id": run.run_id,
        "product_ids": (run.settings or {}).get("product_ids") or [],
        "generated_at": run.generated_at,
        "as_of_date": run.as_of_date,
        "accuracy": accuracy,
        "predictions": predictions,
        "safety_stock": None if reason else safety_stock_estimate(policy, accuracy.rmse),
        "eligibility": {"reason": reason, "live_reason": live_forecast_issue(run, date.today())},
    }


def has_review_evidence(snapshot: dict, diagnostics: dict) -> bool:
    result = snapshot.get("result")
    return (
        diagnostics["status"] == "available"
        and isinstance(snapshot.get("policy"), dict)
        and isinstance(snapshot.get("request"), dict)
        and isinstance(snapshot.get("forecast"), list)
        and isinstance(result, dict)
        and isinstance(result.get("projected_week_end_stock"), list)
        and bool(snapshot.get("decision_date"))
    )


def snapshot_mode(snapshot: dict) -> str | None:
    request = snapshot.get("request")
    return snapshot.get("mode") or (request.get("mode") if isinstance(request, dict) else None)


def order_quantity_allowed(quantity: int, policy: dict) -> bool:
    return quantity == 0 or (
        quantity >= policy["minimum_order_quantity"] and quantity % policy["pack_size"] == 0
    )


def review_options(
    row: InventoryRecommendation,
    evidence_available: bool,
    product: Product | None,
    policy: ReplenishmentPolicy | None,
    stock: Inventory | None,
    supply: list[dict] | None = None,
) -> tuple[list[DecisionAction], str | None]:
    if row.status != "pending":
        return [], None
    if product is None or not product.is_active:
        return ["rejected"], "Product is no longer active"
    if not evidence_available:
        return ["rejected"], "Historical recommendation has incomplete evidence; generate a new recommendation"
    if policy is None or policy_dict(policy) != row.snapshot.get("policy"):
        return ["rejected"], "Policy changed; generate a new recommendation"
    mode = snapshot_mode(row.snapshot)
    if mode not in ("simulation", "live"):
        return ["rejected"], "Historical recommendation has no inventory mode; generate a new recommendation"
    if mode == "live" and (
        row.snapshot.get("decision_date") != date.today().isoformat() or stock is None
        or stock.quantity_on_hand != row.snapshot.get("on_hand")
        or row.snapshot.get("incoming_orders", []) != (supply or [])
    ):
        return ["rejected"], "Inventory or incoming supply snapshot is stale; generate a new recommendation"
    if not order_quantity_allowed(row.suggested_quantity, row.snapshot["policy"]):
        return ["modified", "rejected"], "Suggested quantity must respect MOQ and pack size"
    return ["approved", "modified", "rejected"], None


def serialize_recommendation(row, decision=None, product=None, policy=None, stock=None, *, db=None):
    result = {c.name: getattr(row, c.name) for c in InventoryRecommendation.__table__.columns}
    snapshot = row.snapshot if isinstance(row.snapshot, dict) else {}
    diagnostics = snapshot_diagnostics(snapshot)
    evidence_available = has_review_evidence(snapshot, diagnostics)
    supply = incoming_orders(db, row.product_id) if db is not None and snapshot_mode(snapshot) == "live" else []
    actions, reason = review_options(row, evidence_available, product, policy, stock, supply)
    response_snapshot = {**snapshot, "diagnostics": diagnostics}
    if "financial_impact" not in snapshot and product is not None:
        plan = snapshot.get("result")
        response_snapshot["financial_impact"] = financial_impact(
            product.unit_price, row.suggested_quantity, snapshot.get("on_hand"),
            plan.get("target_stock") if isinstance(plan, dict) else None, diagnostics,
            price_source="current_catalog",
        )
    result["snapshot"] = response_snapshot
    result["evidence_available"] = evidence_available
    result["allowed_review_actions"] = actions
    result["review_block_reason"] = reason
    result["decision"] = ({c.name: getattr(decision, c.name) for c in RecommendationDecision.__table__.columns}
                          if decision else None)
    return result


def recommendation_priority(item: dict) -> RecommendationPriority:
    if not item["evidence_available"]:
        return "evidence_incomplete"
    if item["status"] == "pending" and not any(action != "rejected" for action in item["allowed_review_actions"]):
        return "needs_new_assessment"
    diagnostics = item["snapshot"]["diagnostics"]
    if diagnostics.get("shortage_during_lead_time"):
        return "urgent_shortage"
    result = item["snapshot"].get("result")
    if isinstance(result, dict) and result.get("stockout_risk"):
        return "shortage_projected"
    if diagnostics.get("excess_stock_review") or diagnostics.get("zero_demand_stock_review"):
        return "excess_stock"
    return "replenishment" if item["suggested_quantity"] else "no_order_needed"


def recommendation_query(*, include_archived: bool = False):
    query = select(InventoryRecommendation, RecommendationDecision, Product, ReplenishmentPolicy, Inventory).select_from(
        InventoryRecommendation,
    ).outerjoin(
        RecommendationDecision, RecommendationDecision.recommendation_id == InventoryRecommendation.id,
    ).outerjoin(
        Product, Product.id == InventoryRecommendation.product_id,
    ).outerjoin(
        ReplenishmentPolicy, ReplenishmentPolicy.product_id == InventoryRecommendation.product_id,
    ).outerjoin(
        Inventory, Inventory.product_id == InventoryRecommendation.product_id,
    )

    if not include_archived:
        query = query.where(InventoryRecommendation.snapshot["archived"].as_boolean().is_not(True))
    return query


def list_recommendations(db: Session, limit: int, offset: int, sort_by: str | None = None,
                         sort_direction: str = "asc") -> list[dict]:
    row = InventoryRecommendation
    query = recommendation_query()
    if sort_by:
        columns = {
            "product": func.lower(Product.name),
            "sku": func.lower(Product.sku),
            "date": row.snapshot["decision_date"].as_string(),
            "quantity": row.suggested_quantity,
            "status": row.status,
        }
        query = query.order_by(sort_column(columns[sort_by], sort_direction))
    query = query.order_by(row.id.desc()).limit(limit).offset(offset)
    return [serialize_recommendation(*row, db=db) for row in db.execute(query)]


def get_recommendation(db: Session, recommendation_id: int) -> dict | None:
    query = recommendation_query(include_archived=True).where(InventoryRecommendation.id == recommendation_id)
    row = db.execute(query).one_or_none()
    return serialize_recommendation(*row, db=db) if row is not None else None


def recommendation_inbox(db: Session, mode: str | None, status: str | None, search: str,
                         limit: int, offset: int, run_id: str | None = None,
                         sort_product: str | None = None, sort_by: str | None = None,
                         sort_direction: str = "asc") -> dict:
    row = InventoryRecommendation
    query = recommendation_query().add_columns(ForecastRun.run_id, ForecastRun.as_of_date).outerjoin(
        ForecastRun, ForecastRun.id == row.run_ref_id)
    if mode:
        saved_mode = func.coalesce(row.snapshot["mode"].as_string(), row.snapshot["request"]["mode"].as_string())
        query = query.where(saved_mode == mode)
    if run_id:
        query = query.where(ForecastRun.run_id == run_id)
    if status:
        query = query.where(row.status == status)
    if search.strip():
        query = query.where(or_(Product.name.icontains(search.strip(), autoescape=True),
                                Product.sku.icontains(search.strip(), autoescape=True)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    urgent = row.snapshot["diagnostics"]["shortage_during_lead_time"].as_boolean()
    risk = row.snapshot["result"]["stockout_risk"].as_boolean()
    if not mode:
        query = query.order_by(ForecastRun.as_of_date.desc().nulls_last(), row.run_ref_id.desc())
    priority = case((urgent.is_(True), 0), (risk.is_(True), 1), else_=2)
    if sort_by:
        diagnostics = row.snapshot["diagnostics"]
        excess = or_(diagnostics["excess_stock_review"].as_boolean().is_(True),
                     diagnostics["zero_demand_stock_review"].as_boolean().is_(True))
        columns = {
            "product": func.lower(Product.name),
            "priority": case((urgent.is_(True), 0), (risk.is_(True), 1), (excess, 2),
                             (row.suggested_quantity > 0, 3), else_=4),
            "quantity": row.suggested_quantity,
            "status": case((row.status == "pending", "awaiting decision"), else_=row.status),
        }
        query = query.order_by(sort_column(columns[sort_by], sort_direction))
    elif sort_product:
        query = query.order_by(sort_column(func.lower(Product.name), sort_product))
    query = query.order_by(case((row.status == "pending", 0), else_=1), priority,
                           row.created_at.desc(), row.id.desc()).limit(limit).offset(offset)
    items = []
    for recommendation, decision, product, policy, stock, public_run_id, review_date in db.execute(query):
        item = serialize_recommendation(recommendation, decision, product, policy, stock, db=db)
        items.append({**item, "priority": recommendation_priority(item),
                      "run_id": public_run_id, "review_date": review_date,
                      "product_name": product.name if product else "Unavailable product",
                      "product_sku": product.sku if product else ""})
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def generate_recommendation(db: Session, payload: dict, user_id: int):
    # Product lock serializes duplicate generation requests for the same product.
    product = db.scalar(select(Product).where(Product.id == payload["product_id"]).with_for_update())
    if product is None or not product.is_active:
        raise ValueError("Active product not found")
    policy = db.scalar(select(ReplenishmentPolicy).where(
        ReplenishmentPolicy.product_id == product.id).with_for_update())
    request_key = payload["request_key"]
    existing = db.scalar(select(InventoryRecommendation).where(
        InventoryRecommendation.request_key == request_key))
    if (existing and policy and request_key == f"m5-batch:{payload['run_id']}:{product.id}"
            and (existing.snapshot or {}).get("policy") != policy_dict(policy)):
        # Reusing an M5 forecast after a policy edit should create a new assessment.
        request_key = f"{request_key}:p{policy.version}"
        existing = db.scalar(select(InventoryRecommendation).where(InventoryRecommendation.request_key == request_key))
    if existing:
        snapshot = existing.snapshot if isinstance(existing.snapshot, dict) else {}
        saved_request = snapshot.get("request")
        if (isinstance(saved_request, dict) and payload["mode"] == "simulation"
                and payload["simulated_on_hand"] is None and saved_request.get("simulated_on_hand") is not None
                and snapshot.get("decision_date") == M5_STOCK_DATE.isoformat()
                and is_m5_stock_product(db, product.id)
                and saved_request["simulated_on_hand"] == saved_m5_stock(db, product.id)):
            # Batches created before stock lookup moved to the server sent the same balance explicitly.
            saved_request = {**saved_request, "simulated_on_hand": None}
        if saved_request != payload:
            raise ValueError("request_key already belongs to different inputs")
        return get_recommendation(db, existing.id)
    run = resolve_run(db, payload["run_id"])
    if issue := weekly_run_issue(run):
        raise ValueError(issue)
    accuracy, forecasts = load_weekly_evidence(db, run.id, product.id)
    issue = forecast_eligibility_issue(run, accuracy, forecasts, policy)
    if issue:
        raise ValueError(issue)
    inventory = None
    stock_basis = None
    supply = []
    if payload["mode"] == "live":
        if issue := live_forecast_issue(run, date.today()):
            raise ValueError(issue)
        inventory = db.scalar(select(Inventory).where(Inventory.product_id == product.id).with_for_update())
        if inventory is None:
            raise ValueError("Inventory not initialized")
        on_hand = inventory.quantity_on_hand
        supply = incoming_orders(db, product.id)
    elif is_m5_stock_product(db, product.id):
        if run.as_of_date != M5_STOCK_DATE:
            raise ValueError("Use a May 16, 2016 forecast for recommendations based on the saved M5 stock.")
        on_hand = saved_m5_stock(db, product.id)
        if payload["simulated_on_hand"] is not None and payload["simulated_on_hand"] != on_hand:
            raise ValueError("M5 recommendations use the saved May 16 stock balance.")
        stock_basis = "Saved M5 stock at the end of May 16, 2016"
    else:
        on_hand = payload["simulated_on_hand"]
        if on_hand is None:
            raise ValueError("Enter the on-hand stock assumption for this review.")
    values = policy_dict(policy)
    receipts = weekly_receipts(supply, run.as_of_date) if payload["mode"] == "live" else payload["simulated_receipts"]
    buffer = safety_stock_estimate(policy, accuracy.rmse)
    result = calculate_replenishment([row.predicted_quantity for row in forecasts], on_hand, receipts,
                                      {**values, "safety_stock": buffer["units"]})
    diagnostics = diagnose_recommendation(result, [f.period_start for f in forecasts], policy.lead_time_weeks)
    snapshot = {"request": payload, "policy": values, "on_hand": on_hand,
                "incoming_orders": supply, "receipts": receipts, "safety_stock": buffer,
                "committed": 0, "commitment_assumption": "Completed sales already deducted; reservations unsupported",
                "decision_date": run.as_of_date.isoformat(), "mode": payload["mode"],
                "forecast": [{"period_start": f.period_start.isoformat(), "quantity": str(f.predicted_quantity)}
                             for f in forecasts],
                "model": accuracy.selected_model, "dataset_version": accuracy.details.get("dataset_version"),
                "result": result, "policy_type": "weekly_periodic_review_v1",
                "diagnostics": diagnostics,
                "financial_impact": financial_impact(
                    product.unit_price, result["suggested_quantity"], on_hand, result["target_stock"],
                    diagnostics, price_source="at_generation",
                ),
                "warning": "Advisory only. No purchase order or stock mutation. Receipt timing is weekly."}
    if stock_basis:
        snapshot["stock_basis"] = stock_basis
    row = InventoryRecommendation(request_key=request_key, run_ref_id=run.id,
                                  product_id=product.id, snapshot=snapshot,
                                  suggested_quantity=result["suggested_quantity"], action=result["action"],
                                  status="pending", created_by_user_id=user_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize_recommendation(row, product=product, policy=policy, stock=inventory, db=db)


def review_recommendation(
    db: Session,
    recommendation_id: int,
    values: dict,
    user_id: int,
):
    row = db.scalar(select(InventoryRecommendation).where(
        InventoryRecommendation.id == recommendation_id).with_for_update())
    if row is None:
        raise ValueError("Recommendation not found")
    if row.status != "pending":
        raise ValueError("Recommendation has already been reviewed")
    action = values["action"]
    if action != "rejected":
        snapshot = row.snapshot if isinstance(row.snapshot, dict) else {}
        product = db.scalar(select(Product).where(Product.id == row.product_id).with_for_update())
        policy = db.scalar(select(ReplenishmentPolicy).where(
            ReplenishmentPolicy.product_id == row.product_id).with_for_update())
        stock = None
        if snapshot_mode(snapshot) == "live":
            stock = db.scalar(select(Inventory).where(Inventory.product_id == row.product_id).with_for_update())
        actions, reason = review_options(
            row, has_review_evidence(snapshot, snapshot_diagnostics(snapshot)), product, policy, stock,
            incoming_orders(db, row.product_id) if snapshot_mode(snapshot) == "live" else [],
        )
        if action not in actions:
            raise ValueError(reason)
    quantity = 0 if action == "rejected" else (values["quantity"] if action == "modified" else row.suggested_quantity)
    if quantity and not order_quantity_allowed(quantity, row.snapshot["policy"]):
        raise ValueError("Reviewed quantity must respect MOQ and pack size")
    decision = RecommendationDecision(recommendation_id=row.id, action=action, quantity=quantity,
                                      reason=values.get("reason"), user_id=user_id)
    db.add(decision)
    row.status = action
    db.commit()
    db.refresh(decision)
    return serialize_recommendation(row, decision)
