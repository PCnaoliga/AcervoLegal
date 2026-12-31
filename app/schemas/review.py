from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


Markdown = Annotated[str, StringConstraints(pattern=r"^[^\x00]*$")]


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Markdown


class ReviewEntry(BaseModel):
    review_md_path: str
    content: str
    git_warning: str | None = None


class ReviewSyncError(BaseModel):
    path: str
    message: str


class ReviewSyncSummary(BaseModel):
    checked: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[ReviewSyncError] = Field(default_factory=list)
