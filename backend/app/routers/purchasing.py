from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from database.dependencies import get_db
from models.purchasing import PurchaseOrder
from routers.decisions import execute, require_manager
from schemas.purchasing import CancelRequest, DraftRequest, OrderRequest, ReceiptRequest
from services.purchasing import cancel_order, create_draft, list_orders, place_order, purchasing_candidates, receive_goods, serialize_order

router = APIRouter(prefix="/purchasing", tags=["Purchasing"])


@router.get("/candidates")
def candidates(limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
               user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    return purchasing_candidates(db, limit, offset)


@router.get("/orders")
def orders(status: Literal["draft", "ordered", "partially_received", "received", "cancelled"] | None = None,
           limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
           user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    return list_orders(db, status, limit, offset)


@router.post("/orders")
def draft(payload: DraftRequest, user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    return execute(db, create_draft, payload.recommendation_id, user_id)


@router.get("/orders/{order_id}")
def order(order_id: int, user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    row = db.get(PurchaseOrder, order_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    return serialize_order(db, row)


@router.post("/orders/{order_id}/place")
def place(order_id: int, payload: OrderRequest, user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    return execute(db, place_order, order_id, payload.supplier_name, payload.expected_on, user_id)


@router.post("/orders/{order_id}/receipts")
def receive(order_id: int, payload: ReceiptRequest, user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    return execute(db, receive_goods, order_id, payload.model_dump(), user_id)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: int, payload: CancelRequest, user_id: int = Depends(require_manager), db: Session = Depends(get_db)):
    return execute(db, cancel_order, order_id, payload.reason, user_id)
