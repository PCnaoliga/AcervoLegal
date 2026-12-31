from asyncio import gather
from typing import Literal

from anyio import fail_after
from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import Database, Drive, Reviews
from app.services.storage.base import StorageError
from app.services.storage.gdrive import GoogleDriveDriver

router = APIRouter(tags=["Saúde"])

CheckStatus = Literal["ok", "unavailable"]


class HealthChecks(BaseModel):
    postgres: CheckStatus
    reviews: CheckStatus
    drive_oauth: CheckStatus


class HealthReport(BaseModel):
    status: Literal["ok", "degraded"]
    checks: HealthChecks


async def _check_postgres(session: AsyncSession) -> CheckStatus:
    try:
        with fail_after(3):
            async with session.begin():
                if await session.scalar(text("SELECT 1")) == 1:
                    return "ok"
    except (SQLAlchemyError, OSError, TimeoutError):
        pass
    return "unavailable"


async def _check_drive(drive: GoogleDriveDriver) -> CheckStatus:
    try:
        await drive.check_access()
    except StorageError:
        return "unavailable"
    return "ok"


@router.get(
    "/health",
    response_model=HealthReport,
    responses={503: {"model": HealthReport, "description": "Uma ou mais dependências estão indisponíveis."}},
)
async def get_health(response: Response, session: Database, drive: Drive, reviews: Reviews) -> HealthReport:
    postgres, drive_oauth = await gather(_check_postgres(session), _check_drive(drive))
    try:
        reviews_exist = reviews.root.is_dir()
    except OSError:
        reviews_exist = False
    checks = HealthChecks(postgres=postgres, reviews="ok" if reviews_exist else "unavailable", drive_oauth=drive_oauth)
    if "unavailable" in checks.model_dump().values():
        response.status_code = 503
        return HealthReport(status="degraded", checks=checks)
    return HealthReport(status="ok", checks=checks)
