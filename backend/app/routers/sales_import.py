import csv
import json
import os
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import Numeric, and_, cast, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from database.dependencies import get_db
from models.sales_import import ImportBatch, ImportInvoice, ImportRow
from models.sales_order import SalesOrder
from schemas.sales_import import ImportCommitRequest, ImportPreview, ImportPreviewPage, ImportRowPage, ImportSources
from services.import_validation import FIELDS, MAX_BYTES, MAX_HEADER
from services.sales_import import ImportCommitError, commit_preview, stage_preview, stage_m5, visible_imports
from services.m5_import import catalog
from utils.security.bearer import require_admin
from utils.table_sort import sort_column


router = APIRouter(prefix="/imports", tags=["Historical Sales Imports"])
SOURCE_SYSTEMS = frozenset(
    source.strip() for source in os.getenv("SALES_IMPORT_SOURCES", "business-sales").split(",")
    if source.strip() and source.strip() != "m5"
)


def _mapping_pairs(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("Duplicate mapping fields")
    return mapping


def _visible_batch(db: Session, batch_id: UUID) -> ImportBatch:
    batch = db.scalar(select(ImportBatch).where(
        ImportBatch.id == str(batch_id), visible_imports(datetime.now(timezone.utc)),
    ))
    if batch is None:
        raise HTTPException(404, "Import preview was not found or has expired.")
    return batch


@router.post(
    "/preview", response_model=ImportPreview, status_code=201,
    openapi_extra={"requestBody": {"required": True, "content": {
        "text/csv": {"schema": {"type": "string", "format": "binary"}},
    }}},
)
async def preview(
    request: Request,
    source_system: str = Header(alias="X-Import-Source", min_length=1, max_length=64),
    file_name: str | None = Header(default=None, alias="X-Import-Filename", max_length=160),
    mapping_json: str = Header(default="{}", alias="X-Import-Mapping", max_length=4096),
    current_user: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if source_system not in SOURCE_SYSTEMS:
        raise HTTPException(422, "Choose a configured import source.")
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "text/csv":
        raise HTTPException(415, "Send raw UTF-8 CSV with Content-Type: text/csv.")
    if file_name and (not file_name.isprintable() or "/" in file_name or "\\" in file_name):
        raise HTTPException(422, "Supply a filename without a path or control characters.")
    try:
        mapping = json.loads(mapping_json, object_pairs_hook=_mapping_pairs)
    except (ValueError, RecursionError):
        raise HTTPException(422, "Supply a JSON column mapping with unique canonical fields.") from None
    if not isinstance(mapping, dict) or any(
        field not in FIELDS or not isinstance(header, str) or not 0 < len(header) <= MAX_HEADER
        or "\x00" in header or any(0xD800 <= ord(char) <= 0xDFFF for char in header)
        for field, header in mapping.items()
    ):
        raise HTTPException(422, "Map canonical fields to nonempty CSV headers within the header limit.")

    data = await read_upload(request)
    return await run_in_threadpool(
        stage_preview, db, data, source_system, file_name, mapping, int(current_user["sub"]),
    )


async def read_upload(request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Use a CSV file of at most 10 MiB.")
        data.extend(chunk)

    return bytes(data)


@router.get("/m5/catalog")
def m5_catalog(current_user: dict = Depends(require_admin), db: Session = Depends(get_db)):
    return catalog(db)


@router.post("/m5/preview", response_model=ImportPreview, status_code=201)
async def m5_preview(request: Request, current_user: dict = Depends(require_admin), db: Session = Depends(get_db)):
    data = await read_upload(request)
    try:
        return await run_in_threadpool(stage_m5, db, data, int(current_user["sub"]))
    except ValidationError as error:
        raise HTTPException(422, "Check the M5 store, item selection and three CSV files.") from error
    except (ValueError, csv.Error, ArithmeticError) as error:
        raise HTTPException(422, str(error)) from error


@router.get("", response_model=ImportPreviewPage)
def history(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    sort_by: Literal["uploaded", "file", "source", "status", "rows"] | None = None,
    sort_direction: Literal["asc", "desc"] = "asc",
    current_user: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = select(ImportBatch).where(visible_imports(datetime.now(timezone.utc)))
    if sort_by:
        columns = {
            "uploaded": ImportBatch.created_at,
            "file": func.lower(func.coalesce(ImportBatch.file_name, "CSV upload")),
            "source": func.lower(ImportBatch.source_system),
            "status": ImportBatch.status,
            "rows": ImportBatch.report["row_count"].as_integer(),
        }
        query = query.order_by(sort_column(columns[sort_by], sort_direction))
    items = db.scalars(query.order_by(ImportBatch.created_at.desc(), ImportBatch.id.desc())
                       .offset(offset).limit(limit + 1)).all()
    return {"items": items[:limit], "next_offset": offset + limit if len(items) > limit else None}


@router.get("/sources", response_model=ImportSources)
def sources(current_user: dict = Depends(require_admin)):
    return ImportSources(sources=sorted(SOURCE_SYSTEMS))


@router.get("/{batch_id}", response_model=ImportPreview)
def detail(
    batch_id: UUID,
    current_user: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return _visible_batch(db, batch_id)


@router.post("/{batch_id}/commit", response_model=ImportPreview)
def commit(
    batch_id: UUID,
    payload: ImportCommitRequest,
    current_user: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        return commit_preview(db, str(batch_id), payload.request_key, int(current_user["sub"]), payload.coverage)
    except ImportCommitError as error:
        raise HTTPException(error.status_code, detail={"code": error.code, "message": str(error)}) from None


@router.get("/{batch_id}/rows", response_model=ImportRowPage)
def rows(
    batch_id: UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    sort_by: Literal["row", "invoice", "sku", "quantity", "price", "date", "channel", "issues", "order"] | None = None,
    sort_direction: Literal["asc", "desc"] = "asc",
    current_user: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    batch = _visible_batch(db, batch_id)
    query = select(ImportRow).where(ImportRow.batch_id == str(batch_id))
    line = ImportRow.normalized
    if sort_by == "order" and batch.status == "committed" and batch.source_system == "m5":
        query = query.outerjoin(SalesOrder, SalesOrder.external_reference == line["invoice_no"].as_string()
                               ).order_by(sort_column(SalesOrder.id, sort_direction))
    elif sort_by == "order" and batch.status == "committed":
        query = query.outerjoin(ImportInvoice, and_(
            ImportInvoice.source_system == batch.source_system,
            ImportInvoice.invoice_no == line["invoice_no"].as_string(),
        )).order_by(sort_column(ImportInvoice.sales_order_id, sort_direction))
    elif sort_by and sort_by != "order":
        columns = {
            "row": ImportRow.row_number,
            "invoice": func.lower(line["invoice_no"].as_string()),
            "sku": func.lower(line["sku"].as_string()),
            "quantity": line["quantity"].as_integer(),
            "price": cast(line["unit_price"].as_string(), Numeric(12, 2)),
            "date": line["order_date"].as_string(),
            "channel": func.lower(line["sales_channel"].as_string()),
            "issues": func.json_array_length(ImportRow.issues),
        }
        query = query.order_by(sort_column(columns[sort_by], sort_direction))
    items = db.scalars(query.order_by(ImportRow.row_number).offset(offset).limit(limit + 1)).all()
    page = items[:limit]
    invoices = {row.normalized["invoice_no"] for row in page if row.normalized}
    order_ids = {}
    if batch.status == "committed" and invoices and batch.source_system == "m5":
        order_ids = dict(db.execute(select(SalesOrder.external_reference, SalesOrder.id).where(
            SalesOrder.external_reference.in_(invoices))).tuples().all())
    elif batch.status == "committed" and invoices:
        order_ids = dict(db.execute(select(ImportInvoice.invoice_no, ImportInvoice.sales_order_id).where(
            ImportInvoice.source_system == batch.source_system,
            ImportInvoice.invoice_no.in_(invoices),
        )).tuples().all())
    return {
        "items": [
            {
                "row_number": row.row_number, "normalized": row.normalized, "issues": row.issues,
                "sales_order_id": order_ids.get(row.normalized["invoice_no"]) if row.normalized else None,
            }
            for row in page
        ],
        "next_offset": offset + limit if len(items) > limit else None,
    }
