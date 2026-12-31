from fastapi import APIRouter

from app.api.dependencies import Database, Drive
from app.schemas import SyncSummary
from app.services.sync_service import sync_drive

router = APIRouter(prefix="/sync", tags=["Sincronização"])


@router.post("/drive", response_model=SyncSummary)
async def synchronize_drive(session: Database, drive: Drive) -> SyncSummary:
    return await sync_drive(session, drive)
