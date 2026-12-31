from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.services.storage.gdrive import GoogleDriveDriver


def get_drive(request: Request) -> GoogleDriveDriver:
    return request.app.state.drive


Database = Annotated[AsyncSession, Depends(get_session)]
Drive = Annotated[GoogleDriveDriver, Depends(get_drive)]
