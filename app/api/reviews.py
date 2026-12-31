from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import Database, Reviews, require_item
from app.models import Item
from app.schemas.review import ReviewBody, ReviewEntry
from app.services.reviews_git import ReviewError, ReviewsGit, SavedReview

router = APIRouter(prefix="/items", tags=["Resenhas"])


async def save_review(
    session: AsyncSession, store: ReviewsGit, item: Item, saved: SavedReview,
) -> ReviewEntry:
    item.review_md_path = saved.path
    item.review_cache = saved.document.body
    await session.commit()
    warning = await run_in_threadpool(store.commit, saved)
    return ReviewEntry(review_md_path=saved.path, content=saved.document.text, git_warning=warning)


@router.post("/{item_id}/init-review", response_model=ReviewEntry)
async def init_review(item_id: UUID, session: Database, reviews: Reviews) -> ReviewEntry:
    item = await require_item(session, item_id, lock=True)
    try:
        saved = await run_in_threadpool(reviews.initialize, item)
    except ReviewError as error:
        raise HTTPException(409, str(error)) from error
    return await save_review(session, reviews, item, saved)


@router.put(
    "/{item_id}/review",
    response_model=ReviewEntry,
    openapi_extra={"requestBody": {"required": True, "content": {
        "text/markdown": {"schema": {"type": "string"}},
        "application/json": {"schema": ReviewBody.model_json_schema()},
    }}},
)
async def update_review(item_id: UUID, request: Request, session: Database, reviews: Reviews) -> ReviewEntry:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type not in {"text/markdown", "application/json"}:
        raise HTTPException(415, "Envie text/markdown ou application/json com o campo content.")
    raw = await request.body()
    try:
        payload = (
            ReviewBody(content=raw.decode("utf-8"))
            if media_type == "text/markdown"
            else ReviewBody.model_validate_json(raw)
        )
    except (UnicodeError, ValidationError) as error:
        raise HTTPException(422, "Envie conteúdo Markdown válido, codificado em UTF-8.") from error
    item = await require_item(session, item_id, lock=True)
    try:
        saved = await run_in_threadpool(reviews.update_body, item, payload.content)
    except ReviewError as error:
        raise HTTPException(409, str(error)) from error
    return await save_review(session, reviews, item, saved)
