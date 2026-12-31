import logging
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from anyio import CancelScope
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from app.api.dependencies import Database, Drive, Reviews, require_item
from app.catalog import Category, file_format
from app.models import Item, Quote
from app.schemas.item import ItemCreate, ItemDetail, ItemFile, ItemFilters, ItemPage, ItemPatch, ItemRead
from app.schemas.quote import QuoteCreate, QuoteRead
from app.schemas.reading import reading_values
from app.services.catalog_files import GDRIVE, DriveFile, insert_drive_file, mime_for
from app.services.catalog_query import query_catalog, read_item_detail
from app.services.reviews_git import ReviewError
from app.services.storage.base import StorageError, StorageNotFound

router = APIRouter(prefix="/items", tags=["Catálogo"])
logger = logging.getLogger(__name__)


def _item_values(payload: ItemCreate | ItemPatch, total_pages: int | None) -> dict:
    values = payload.model_dump(exclude_unset=True)
    if "author" in values and not values["author"]:
        values["author"] = None
    try:
        return reading_values(values, total_pages)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post("", status_code=201, response_model=ItemRead)
async def create_item(payload: ItemCreate, session: Database) -> Item:
    item = Item(**_item_values(payload, payload.total_pages))
    session.add(item)
    await session.commit()
    return item


@router.get("", response_model=ItemPage)
async def list_items(session: Database, filters: Annotated[ItemFilters, Query()]) -> ItemPage:
    return await query_catalog(session, filters)


@router.post("/upload", status_code=201, response_model=ItemFile)
async def upload_item(
    session: Database,
    drive: Drive,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form(min_length=1, max_length=500)],
    category: Annotated[Category, Form()],
    author: Annotated[str | None, Form(max_length=500)] = None,
    tags: Annotated[list[str] | None, Form(description="Repita o campo para enviar várias tags.")] = None,
) -> Item:
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    fmt = file_format(filename)
    clean_title = title.strip()
    clean_tags = [tag.strip() for tag in tags or [] if tag.strip()]
    if not clean_title or any("\x00" in part for part in [filename, title, author or "", *clean_tags]):
        raise HTTPException(422, "Título vazio ou metadados inválidos.")
    if fmt is None:
        raise HTTPException(415, "Extensão de arquivo não suportada.")

    digest = sha256()
    size = 0
    while chunk := await file.read(1024 * 1024):
        digest.update(chunk)
        size += len(chunk)
    checksum = digest.hexdigest()
    existing = await session.scalar(select(Item.id).where(Item.sha256 == checksum))
    await session.rollback()
    if existing is not None:
        raise HTTPException(409, "Já existe um item com o mesmo SHA-256.")

    await file.seek(0)
    mime_type = mime_for(filename, file.content_type)
    uploaded = await drive.upload(file.file, filename, mime_type, category)
    ref = uploaded["storage_ref"]
    item = await insert_drive_file(session, DriveFile(
        title=clean_title,
        author=(author or "").strip() or None,
        category=category,
        format=fmt,
        storage_ref=ref,
        drive_path=uploaded["drive_path"],
        mime_type=mime_type,
        file_size_bytes=size,
        sha256=checksum,
        tags=clean_tags,
    ))
    if item is None:
        # Um sync concorrente pode ter indexado este mesmo ID. Nesse caso, preserve o arquivo.
        linked = await session.scalar(select(Item.id).where(
            Item.storage_driver == GDRIVE, Item.storage_ref == ref,
        ))
        await session.rollback()
        if linked is None:
            try:
                await drive.delete(ref)
            except StorageNotFound:
                pass
            except StorageError:
                logger.warning("Não foi possível remover a cópia duplicada no Drive (ID %s).", ref)
        raise HTTPException(409, "O arquivo já foi catalogado pelo ID do Drive ou pelo SHA-256.")
    await session.commit()
    return item


@router.get("/{item_id}", response_model=ItemDetail)
async def get_item(item_id: UUID, session: Database) -> ItemDetail:
    item = await require_item(session, item_id)
    return await read_item_detail(session, item)


@router.patch("/{item_id}", response_model=ItemDetail)
async def patch_item(item_id: UUID, payload: ItemPatch, session: Database, reviews: Reviews) -> ItemDetail:
    item = await require_item(session, item_id, lock=True)
    values = _item_values(payload, item.total_pages)
    changes = {key: value for key, value in values.items() if getattr(item, key) != value}
    saved = None
    if changes:
        for key, value in changes.items():
            setattr(item, key, value)
        item.updated_at = datetime.now(timezone.utc)
        if item.review_md_path:
            try:
                saved = await run_in_threadpool(reviews.sync_item_frontmatter, item, set(changes))
            except ReviewError as error:
                raise HTTPException(409, str(error)) from error
            item.review_cache = saved.document.body
    await session.commit()
    warning = await run_in_threadpool(reviews.commit, saved) if saved else None
    return await read_item_detail(session, item, warning)


@router.post("/{item_id}/quotes", status_code=201, response_model=QuoteRead)
async def add_quote(item_id: UUID, payload: QuoteCreate, session: Database) -> Quote:
    item = await require_item(session, item_id)
    quotation = Quote(item_id=item.id, **payload.model_dump())
    session.add(quotation)
    await session.commit()
    return quotation


class FileStreamingResponse(StreamingResponse):
    def __init__(self, stream: AsyncGenerator[bytes, None], first: bytes | None, **kwargs):
        self._stream = stream

        async def content():
            if first is not None:
                yield first
            async for chunk in stream:
                yield chunk

        super().__init__(content(), **kwargs)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with CancelScope(shield=True):
                await self._stream.aclose()


@router.get(
    "/{item_id}/file",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}},
)
async def download_item(item_id: UUID, session: Database, drive: Drive) -> StreamingResponse:
    record = (await session.execute(select(
        Item.storage_driver, Item.storage_ref, Item.mime_type, Item.drive_path,
    ).where(Item.id == item_id))).one_or_none()
    await session.rollback()
    if not record or record.storage_driver != GDRIVE or not record.storage_ref:
        raise HTTPException(404, "Item sem arquivo disponível.")

    filename = PurePosixPath(record.drive_path or "").name or str(item_id)
    stream = drive.download_stream(record.storage_ref)
    try:
        first = await anext(stream, None)
    except StorageNotFound as error:
        raise HTTPException(404, str(error)) from error
    return FileStreamingResponse(
        stream,
        first,
        media_type=mime_for(filename, record.mime_type),
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
        },
    )
