from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.reading import PositivePage

QuoteContent = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00]*$")]
QuoteNote = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]*$")]


class QuoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: PositivePage | None = None
    content: QuoteContent
    note: QuoteNote | None = None


class QuoteRead(QuoteCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    item_id: UUID
    created_at: datetime
