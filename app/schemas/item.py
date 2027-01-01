from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.catalog import Category, Status
from app.review_paths import review_path_parts
from app.schemas.quote import QuoteRead
from app.schemas.reading import PositivePage, Rating, ReadingUpdate, Tag, Title

Author = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500, pattern=r"^[^\x00]*$")]
ItemFormat = Literal["pdf", "epub", "mobi", "md", "txt", "web"]


class ItemCreate(ReadingUpdate):
    title: Title
    category: Category
    author: Author | None = None
    format: ItemFormat | None = None
    total_pages: PositivePage | None = None


class ItemPatch(ReadingUpdate):
    title: Title | None = None
    author: Author | None = None

    @model_validator(mode="after")
    def non_nullable_title(self):
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("title não pode ser nulo.")
        return self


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


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    author: str | None
    category: Category
    format: str | None
    total_pages: int | None
    storage_driver: str | None
    storage_ref: str | None
    drive_path: str | None
    mime_type: str | None
    file_size_bytes: int | None
    sha256: str | None
    tags: list[str]
    status: Status
    progress_page: int
    progress_percent: float
    rating: float | None
    review_md_path: str | None
    source_link_id: UUID | None
    created_at: datetime
    updated_at: datetime

    @field_validator("review_md_path")
    @classmethod
    def relative_review_path(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                review_path_parts(value)
            except ValueError:
                return None  # Não devolve caminhos inválidos vindos de dados legados.
        return value


class ItemDetail(ItemRead):
    review_cache: str | None
    quotes: list[QuoteRead] = Field(default_factory=list)
    git_warning: str | None = None


class ItemPage(BaseModel):
    items: list[ItemRead]
    total: int
    page: int
    page_size: int


class ItemFilters(BaseModel):
    category: Category | None = None
    status: Status | None = None
    tag: Tag | None = None
    min_rating: Rating | None = None
    q: str | None = Field(default=None, max_length=300, pattern=r"^[^\x00]*$")
    page: int = Field(default=1, ge=1, le=2_147_483_647)
    page_size: int = Field(default=20, ge=1, le=100)
