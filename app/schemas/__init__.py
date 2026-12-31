from pydantic import BaseModel, Field


class SyncError(BaseModel):
    path: str
    storage_ref: str
    message: str


class SyncSummary(BaseModel):
    checked: int = 0
    added: int = 0
    skipped_duplicate: int = 0
    errors: list[SyncError] = Field(default_factory=list)
