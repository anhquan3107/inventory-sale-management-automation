from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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


class ImportCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_key: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._:-]+$")


class ImportCommitSummary(BaseModel):
    imported_invoices: int
    duplicate_invoices: int
    imported_items: int
    imported_total: str


class ImportPreview(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_system: str
    file_name: str | None
    file_sha256: str
    parser_version: int
    mapping: dict[str, str]
    status: Literal["ready", "blocked", "committed"]
    report: PreviewReport
    uploaded_by_user_id: int
    created_at: datetime
    expires_at: datetime
    committed_at: datetime | None
    committed_by_user_id: int | None
    commit_summary: ImportCommitSummary | None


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
