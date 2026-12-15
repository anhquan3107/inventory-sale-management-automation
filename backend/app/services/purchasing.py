from datetime import date, datetime, timezone
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from models.forecast_evidence import ForecastCoverage
from models.inventory import Inventory
from models.inventory_log import InventoryLog
from models.product import Product
from models.purchasing import GoodsReceipt, PurchaseOrder
from models.replenishment import InventoryRecommendation, RecommendationDecision, ReplenishmentPolicy
from services.incoming_supply import incoming_orders
from services.m5_stock import M5_STOCK_DATE, is_m5_stock_product, saved_m5_stock


def is_m5_purchase(db: Session, recommendation: InventoryRecommendation) -> bool:
    snapshot = recommendation.snapshot or {}
    return (snapshot.get("mode") == "simulation"
            and snapshot.get("decision_date") == M5_STOCK_DATE.isoformat()
            and is_m5_stock_product(db, recommendation.product_id))


def source_issue(db: Session, recommendation: InventoryRecommendation, decision: RecommendationDecision | None) -> str | None:
    snapshot = recommendation.snapshot or {}
    demo = is_m5_purchase(db, recommendation)
    if not demo and snapshot.get("mode") != "live":
        return "Use an operational approval or a recommendation from the saved May 16 M5 stock"
    if snapshot.get("archived"):
        return "This recommendation is archived"
    if recommendation.status not in ("approved", "modified") or decision is None or decision.action != recommendation.status:
        return "Approve or modify the recommendation in the decision inbox first"
    if decision.quantity <= 0:
        return "A positive reviewed quantity is required"
    if demo:
        try:
            saved_stock = saved_m5_stock(db, recommendation.product_id)
        except ValueError as error:
            return str(error)
        if saved_stock != snapshot.get("on_hand"):
            return "Generate a new recommendation using the saved May 16 balance"
    else:
        try:
            age = (date.today() - date.fromisoformat(snapshot["decision_date"])).days
        except (KeyError, TypeError, ValueError):
            return "A dated operational assessment is required"
        if not 0 <= age < 7:
            return "Assessment is outside its weekly review period; prepare and review a new recommendation"
    product = db.get(Product, recommendation.product_id)
    policy = db.get(ReplenishmentPolicy, recommendation.product_id)
    stock = db.scalar(select(Inventory).where(Inventory.product_id == recommendation.product_id))
    if product is None or not product.is_active:
        return "Product is no longer active"
    if policy is None or {c.name: getattr(policy, c.name) for c in policy.__table__.columns} != snapshot.get("policy"):
        return "Policy changed; prepare and review a new recommendation"
    if stock is None:
        return "Initialize inventory before creating a purchase order"
    if not demo and (stock.quantity_on_hand != snapshot.get("on_hand")
                     or incoming_orders(db, product.id) != snapshot.get("incoming_orders", [])):
        return "Inventory or incoming supply changed; prepare and review a new recommendation"
    if decision.quantity < policy.minimum_order_quantity or decision.quantity % policy.pack_size:
        return "Reviewed quantity must respect MOQ and pack size"
    return None


def serialize_order(db: Session, row: PurchaseOrder) -> dict:
    product = db.get(Product, row.product_id)
    recommendation = db.get(InventoryRecommendation, row.recommendation_id)
    demo = recommendation is not None and (
        recommendation.snapshot.get("mode") == "historical_sandbox" or is_m5_purchase(db, recommendation))
    receipts = list(db.scalars(select(GoodsReceipt).where(GoodsReceipt.purchase_order_id == row.id).order_by(GoodsReceipt.id)))
    return {**{c.name: getattr(row, c.name) for c in row.__table__.columns},
            "is_m5_demo": demo,
            "order_number": f"PO-{row.id:06d}", "product_name": product.name, "product_sku": product.sku,
            "outstanding_quantity": row.quantity - row.received_quantity if row.status != "cancelled" else 0,
            "cancelled_quantity": row.quantity - row.received_quantity if row.status == "cancelled" else 0,
            "overdue": row.status in ("ordered", "partially_received") and row.expected_on < date.today(),
            "receipts": [{c.name: getattr(receipt, c.name) for c in receipt.__table__.columns} for receipt in receipts]}


def list_orders(db: Session, status: str | None, limit: int, offset: int) -> dict:
    query = select(PurchaseOrder)
    if status:
        query = query.where(PurchaseOrder.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(PurchaseOrder.id.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [serialize_order(db, row) for row in rows]}


def purchasing_candidates(db: Session, limit: int, offset: int) -> dict:
    snapshot = InventoryRecommendation.snapshot
    from_m5 = select(ForecastCoverage.product_id).where(
        ForecastCoverage.product_id == InventoryRecommendation.product_id,
        ForecastCoverage.source == "m5", ForecastCoverage.configuration["store_id"].as_string() == "CA_1",
    ).exists()
    query = select(InventoryRecommendation, RecommendationDecision, Product).join(
        RecommendationDecision, RecommendationDecision.recommendation_id == InventoryRecommendation.id).join(
        Product, Product.id == InventoryRecommendation.product_id).where(
        InventoryRecommendation.status.in_(("approved", "modified")), RecommendationDecision.quantity > 0,
        snapshot["archived"].as_boolean().is_not(True),
        or_(snapshot["mode"].as_string() == "live",
            and_(snapshot["mode"].as_string() == "simulation",
                 snapshot["decision_date"].as_string() == M5_STOCK_DATE.isoformat(), from_m5)),
        ~select(PurchaseOrder.id).where(PurchaseOrder.recommendation_id == InventoryRecommendation.id).exists())
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(InventoryRecommendation.id.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [{"recommendation_id": row.id, "product_name": product.name,
            "product_sku": product.sku, "quantity": decision.quantity, "decision_date": row.snapshot.get("decision_date"),
            "is_m5_demo": is_m5_purchase(db, row), "block_reason": source_issue(db, row, decision)} for row, decision, product in rows]}


def create_draft(db: Session, recommendation_id: int, user_id: int) -> dict:
    recommendation = db.get(InventoryRecommendation, recommendation_id)
    if recommendation is None:
        raise ValueError("Recommendation not found")
    db.scalar(select(Product).where(Product.id == recommendation.product_id).with_for_update())
    existing = db.scalar(select(PurchaseOrder).where(PurchaseOrder.recommendation_id == recommendation_id))
    if existing:
        return serialize_order(db, existing)
    decision = db.scalar(select(RecommendationDecision).where(RecommendationDecision.recommendation_id == recommendation_id))
    if issue := source_issue(db, recommendation, decision):
        raise ValueError(issue)
    row = PurchaseOrder(recommendation_id=recommendation_id, product_id=recommendation.product_id,
                        quantity=decision.quantity, received_quantity=0, status="draft", created_by_user_id=user_id)
    db.add(row)
    db.commit()
    return serialize_order(db, row)


def locked_order(db: Session, order_id: int) -> PurchaseOrder:
    row = db.get(PurchaseOrder, order_id)
    if row is None:
        raise ValueError("Purchase order not found")
    # All purchasing writes lock product first, matching recommendation generation.
    db.scalar(select(Product).where(Product.id == row.product_id).with_for_update())
    return db.scalar(select(PurchaseOrder).where(PurchaseOrder.id == order_id).with_for_update().execution_options(populate_existing=True))


def place_order(db: Session, order_id: int, supplier_name: str, expected_on: date, user_id: int) -> dict:
    row = locked_order(db, order_id)
    if row.status != "draft":
        raise ValueError("Only draft orders can be marked ordered")
    if not supplier_name.strip() or expected_on < date.today():
        raise ValueError("Supplier and an expected arrival date on or after today are required")
    recommendation = db.get(InventoryRecommendation, row.recommendation_id)
    decision = db.scalar(select(RecommendationDecision).where(RecommendationDecision.recommendation_id == row.recommendation_id))
    if issue := source_issue(db, recommendation, decision):
        raise ValueError(issue)
    row.supplier_name, row.expected_on = supplier_name.strip(), expected_on
    row.status, row.ordered_on, row.ordered_by_user_id = "ordered", date.today(), user_id
    db.commit()
    return serialize_order(db, row)


def receive_goods(db: Session, order_id: int, values: dict, user_id: int) -> dict:
    row = locked_order(db, order_id)
    existing = db.scalar(select(GoodsReceipt).where(GoodsReceipt.request_key == values["request_key"]))
    if existing:
        if (existing.purchase_order_id, existing.quantity, existing.received_on, existing.reference) != (
            order_id, values["quantity"], values["received_on"], values["reference"].strip()):
            raise ValueError("Receipt request key already belongs to different inputs")
        return serialize_order(db, row)
    if row.status not in ("ordered", "partially_received"):
        raise ValueError("Goods can only be received against outstanding ordered supply")
    if db.scalar(select(GoodsReceipt.id).where(GoodsReceipt.purchase_order_id == order_id,
                                             GoodsReceipt.reference == values["reference"].strip())):
        raise ValueError("This delivery reference has already been received for this order")
    if not values["reference"].strip() or not row.ordered_on <= values["received_on"] <= date.today():
        raise ValueError("Receipt reference and a delivery date between order date and today are required")
    quantity = values["quantity"]
    if quantity <= 0 or quantity > row.quantity - row.received_quantity:
        raise ValueError("Receipt quantity must be positive and cannot exceed outstanding quantity")
    stock = db.scalar(select(Inventory).where(Inventory.product_id == row.product_id).with_for_update())
    if stock is None:
        raise ValueError("Initialize inventory before receiving goods")
    receipt = GoodsReceipt(purchase_order_id=row.id, request_key=values["request_key"], quantity=quantity,
                           received_on=values["received_on"], reference=values["reference"].strip(), received_by_user_id=user_id)
    db.add(receipt)
    db.flush()
    before = stock.quantity_on_hand
    stock.quantity_on_hand += quantity
    stock.last_updated = datetime.now(timezone.utc)
    db.add(InventoryLog(product_id=row.product_id, change_quantity=quantity, quantity_before=before,
                        quantity_after=stock.quantity_on_hand, log_type="RESTOCK", reference_id=receipt.id))
    row.received_quantity += quantity
    row.status = "received" if row.received_quantity == row.quantity else "partially_received"
    db.commit()
    return serialize_order(db, row)


def cancel_order(db: Session, order_id: int, reason: str, user_id: int) -> dict:
    row = locked_order(db, order_id)
    if row.status not in ("draft", "ordered", "partially_received") or not reason.strip():
        raise ValueError("Only open orders can be cancelled, with a reason")
    row.status, row.cancellation_reason, row.cancelled_by_user_id = "cancelled", reason.strip(), user_id
    db.commit()
    return serialize_order(db, row)
