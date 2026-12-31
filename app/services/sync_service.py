from contextlib import aclosing
from hashlib import sha256
from pathlib import PurePosixPath

from sqlalchemy import Text, any_, bindparam, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import file_format
from app.models import Item
from app.schemas import SyncError, SyncSummary
from app.services.catalog_files import GDRIVE, DriveFile, insert_drive_file, mime_for
from app.services.storage.base import StorageError
from app.services.storage.gdrive import FOLDER_MIME, GoogleDriveDriver


async def sync_drive(session: AsyncSession, driver: GoogleDriveDriver) -> SyncSummary:
    summary = SyncSummary()
    roots = await driver.category_folders()
    pending = [(category, folder.id, folder.path) for category, folder in roots.items()]
    visited = set()

    while pending:
        category, folder_id, folder_path = pending.pop()
        if folder_id in visited:
            continue
        visited.add(folder_id)
        try:
            children = await driver.list_files(folder_id)
        except StorageError as error:
            summary.errors.append(SyncError(path=folder_path, storage_ref=folder_id, message=str(error)))
            continue

        files = []
        for child in children:
            if child["mimeType"] == FOLDER_MIME:
                pending.append((category, child["id"], f"{folder_path}/{child['name']}"))
            else:
                files.append(child)
        if not files:
            continue

        refs = [file["id"] for file in files]
        query = select(Item.storage_ref).where(
            Item.storage_driver == GDRIVE,
            Item.storage_ref == any_(bindparam("refs", type_=ARRAY(Text))),
        )
        known = set(await session.scalars(query, {"refs": refs}))
        await session.rollback()  # Não mantém uma transação aberta durante o download.

        for child in files:
            summary.checked += 1
            ref, name = child["id"], child["name"]
            if ref in known:
                summary.skipped_duplicate += 1
                continue
            path = f"{folder_path}/{name}"
            fmt = file_format(name)
            if not fmt or child["mimeType"].startswith("application/vnd.google-apps."):
                summary.errors.append(SyncError(
                    path=path, storage_ref=ref, message="Formato não suportado ou arquivo nativo do Google."
                ))
                continue
            digest = sha256()
            size = 0
            try:
                async with aclosing(driver.download_stream(ref)) as stream:
                    async for chunk in stream:
                        digest.update(chunk)
                        size += len(chunk)
            except StorageError as error:
                summary.errors.append(SyncError(path=path, storage_ref=ref, message=str(error)))
                continue
            item = await insert_drive_file(session, DriveFile(
                title=PurePosixPath(name).stem,
                category=category,
                format=fmt,
                storage_ref=ref,
                drive_path=path,
                mime_type=mime_for(name, child["mimeType"]),
                file_size_bytes=size,
                sha256=digest.hexdigest(),
            ))
            await session.commit()
            if item is None:
                summary.skipped_duplicate += 1
            else:
                summary.added += 1

    return summary
