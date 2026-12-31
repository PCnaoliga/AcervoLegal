from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CHAR,
    CheckConstraint,
    DateTime,
    Enum,
    FetchedValue,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.catalog import Category, Status
from app.database import Base


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (
        UniqueConstraint("sha256", name="uq_items_sha256"),
        UniqueConstraint("storage_driver", "storage_ref", name="uq_items_storage_ref"),
        CheckConstraint("progress_percent BETWEEN 0 AND 100", name="ck_items_progress_percent"),
        CheckConstraint("progress_page >= 0", name="ck_items_progress_page"),
        CheckConstraint("total_pages > 0", name="ck_items_total_pages"),
        CheckConstraint("file_size_bytes >= 0", name="ck_items_file_size"),
        CheckConstraint("rating BETWEEN 0 AND 10", name="ck_items_rating"),
        Index("ix_items_search_vector", "search_vector", postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID, primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(Text)
    category: Mapped[Category] = mapped_column(Enum(Category, name="item_category"))
    format: Mapped[str | None] = mapped_column(String(20))
    total_pages: Mapped[int | None]
    storage_driver: Mapped[str | None] = mapped_column(String(30))
    storage_ref: Mapped[str | None] = mapped_column(Text)
    drive_path: Mapped[str | None] = mapped_column(Text)
    mime_type: Mapped[str | None] = mapped_column(String(100))
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(CHAR(64))
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    status: Mapped[Status] = mapped_column(Enum(Status, name="item_status"), server_default="quero_ler")
    progress_page: Mapped[int] = mapped_column(server_default=text("0"))
    progress_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default=text("0"))
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    review_md_path: Mapped[str | None] = mapped_column(Text)
    review_cache: Mapped[str | None] = mapped_column(Text)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, server_default=FetchedValue(), server_onupdate=FetchedValue()
    )
    source_link_id: Mapped[UUID | None] = mapped_column(PG_UUID)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Quote(Base):
    __tablename__ = "quotes"

    id: Mapped[UUID] = mapped_column(PG_UUID, primary_key=True, default=uuid4)
    item_id: Mapped[UUID] = mapped_column(
        PG_UUID, ForeignKey("items.id", ondelete="CASCADE"), index=True
    )
    page: Mapped[int | None]
    content: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
