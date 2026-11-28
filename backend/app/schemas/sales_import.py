from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class ImportIssue(BaseModel):
    code: str
    message: str
    row: int | None
    field: str | None
    warning: bool


class PreviewReport(BaseModel):
    headers: list[str]
    row_count: int
    valid_row_count: int
    eligible_invoice_count: int
    error_count: int
    warning_count: int
    issues: list[ImportIssue]


class ImportPreview(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_system: str
    file_name: str | None
    file_sha256: str
    parser_version: int
    mapping: dict[str, str]
    status: Literal["ready", "blocked"]
    report: PreviewReport
    uploaded_by_user_id: int
    created_at: datetime
    expires_at: datetime


class ImportPreviewRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    row_number: int
    normalized: dict | None
    issues: list[ImportIssue]


class ImportPreviewPage(BaseModel):
    items: list[ImportPreview]
    next_offset: int | None


class ImportRowPage(BaseModel):
    items: list[ImportPreviewRow]
    next_offset: int | None
