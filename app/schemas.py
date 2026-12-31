from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.catalog import Category, Status


class ItemFile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    author: str | None
    category: Category
    format: str
    storage_driver: str
    storage_ref: str
    drive_path: str
    mime_type: str
    file_size_bytes: int
    sha256: str
    tags: list[str]
    status: Status
    created_at: datetime


class SyncError(BaseModel):
    path: str
    storage_ref: str
    message: str


class SyncSummary(BaseModel):
    checked: int = 0
    added: int = 0
    skipped_duplicate: int = 0
    errors: list[SyncError] = Field(default_factory=list)
