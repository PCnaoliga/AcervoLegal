from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.catalog import Status

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]*$")]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]*$")]
Page = Annotated[int, Field(ge=0, le=2_147_483_647)]
PositivePage = Annotated[int, Field(ge=1, le=2_147_483_647)]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]
Rating = Annotated[Decimal, Field(ge=0, le=10, decimal_places=1)]


class ReadingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Status | None = None
    progress_page: Page | None = None
    progress_percent: Percent | None = None
    rating: Rating | None = None
    tags: list[Tag] | None = None

    @model_validator(mode="after")
    def non_nullable_fields(self):
        for field in self.model_fields_set & {"status", "progress_page", "progress_percent", "tags"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} não pode ser nulo.")
        return self


def reading_values(values: dict, total_pages: int | None) -> dict:
    if total_pages is not None and "progress_page" in values:
        page = values["progress_page"]
        if page > total_pages:
            raise ValueError("progress_page não pode ultrapassar total_pages.")
        if "progress_percent" not in values:
            percent = (Decimal(page) * 100 / total_pages).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return {**values, "progress_percent": percent}
    return values
