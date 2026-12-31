import mimetypes
import re
from dataclasses import asdict, dataclass, field
from typing import Literal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import Category
from app.models import Item

GDRIVE = "gdrive"
GENERIC_MIME = "application/octet-stream"
_MIME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]*/[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]*")


def mime_for(filename: str, provided: str | None) -> str:
    candidate = (provided or "").split(";", 1)[0].strip().lower()
    if not candidate or candidate == GENERIC_MIME:
        candidate = mimetypes.guess_type(filename)[0] or GENERIC_MIME
    if len(candidate) > 100 or not _MIME.fullmatch(candidate):
        return GENERIC_MIME
    return candidate


@dataclass(frozen=True)
class DriveFile:
    title: str
    category: Category
    format: str
    storage_ref: str
    drive_path: str
    mime_type: str
    file_size_bytes: int
    sha256: str
    author: str | None = None
    tags: list[str] = field(default_factory=list)
    storage_driver: Literal["gdrive"] = GDRIVE


async def insert_drive_file(session: AsyncSession, file: DriveFile) -> Item | None:
    statement = insert(Item).values(**asdict(file)).on_conflict_do_nothing().returning(Item)
    return (await session.execute(statement)).scalar_one_or_none()
