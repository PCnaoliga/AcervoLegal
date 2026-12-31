from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import Item
from app.services.reviews_git import ReviewsGit
from app.services.storage.gdrive import GoogleDriveDriver


def get_drive(request: Request) -> GoogleDriveDriver:
    return request.app.state.drive


def get_reviews(request: Request) -> ReviewsGit:
    return request.app.state.reviews


async def require_item(session: AsyncSession, item_id: UUID, *, lock: bool = False) -> Item:
    item = await session.get(Item, item_id, with_for_update=lock)
    if item is None:
        raise HTTPException(404, "Item não encontrado.")
    return item


Database = Annotated[AsyncSession, Depends(get_session)]
Drive = Annotated[GoogleDriveDriver, Depends(get_drive)]
Reviews = Annotated[ReviewsGit, Depends(get_reviews)]
