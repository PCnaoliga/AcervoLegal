from fastapi import APIRouter, HTTPException

from app.api.dependencies import Database, Drive, Reviews
from app.schemas import SyncSummary
from app.schemas.review import ReviewSyncSummary
from app.services.reviews_git import ReviewError
from app.services.reviews_sync import sync_reviews
from app.services.sync_service import sync_drive

router = APIRouter(prefix="/sync", tags=["Sincronização"])


@router.post("/drive", response_model=SyncSummary)
async def synchronize_drive(session: Database, drive: Drive) -> SyncSummary:
    return await sync_drive(session, drive)


@router.post("/reviews", response_model=ReviewSyncSummary)
async def synchronize_reviews(session: Database, reviews: Reviews) -> ReviewSyncSummary:
    try:
        return await sync_reviews(session, reviews)
    except ReviewError as error:
        raise HTTPException(409, str(error)) from error
