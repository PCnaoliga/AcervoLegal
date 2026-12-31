from collections import defaultdict
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.models import Item
from app.schemas.reading import ReadingUpdate, reading_values
from app.schemas.review import ReviewSyncError, ReviewSyncSummary
from app.services.reviews_git import ReviewError, ReviewsGit


def _find_linked_reviews(store: ReviewsGit) -> tuple[ReviewSyncSummary, dict[UUID, list[str]]]:
    paths = store.paths()
    summary = ReviewSyncSummary(checked=len(paths))
    linked: dict[UUID, list[str]] = defaultdict(list)
    for path in paths:
        try:
            document = store.read(path)
            item_id = document.item_id if document else None
        except ReviewError as error:
            summary.errors.append(ReviewSyncError(path=path, message=str(error)))
            continue
        if item_id is None:
            summary.skipped += 1
        else:
            linked[item_id].append(path)
    return summary, linked


async def sync_reviews(session: AsyncSession, store: ReviewsGit) -> ReviewSyncSummary:
    summary, linked = await run_in_threadpool(_find_linked_reviews, store)
    for item_id, paths in linked.items():
        if len(paths) != 1:
            for path in paths:
                summary.errors.append(ReviewSyncError(path=path, message="acervo_id presente em mais de uma resenha."))
            continue
        path = paths[0]
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            await session.rollback()
            summary.skipped += 1
            continue
        try:
            # Usa a versão mais recente depois de obter o lock do item.
            document = await run_in_threadpool(store.read, path)
            if document is None or document.item_id != item_id:
                raise ReviewError("O acervo_id mudou durante a sincronização.")
            metadata = {key: document.metadata[key] for key in ReadingUpdate.model_fields if key in document.metadata}
            reading = ReadingUpdate.model_validate(metadata).model_dump(exclude_unset=True)
            values = {**reading_values(reading, item.total_pages), "review_md_path": path, "review_cache": document.body}
        except ValidationError as error:
            fields = sorted({str(part) for entry in error.errors() for part in entry["loc"][:1]})
            message = f"Metadados de leitura inválidos: {', '.join(fields)}." if fields else "Metadados de leitura inválidos."
            summary.errors.append(ReviewSyncError(path=path, message=message))
            await session.rollback()
            continue
        except (ReviewError, ValueError) as error:
            summary.errors.append(ReviewSyncError(path=path, message=str(error)))
            await session.rollback()
            continue

        changed = {key: value for key, value in values.items() if getattr(item, key) != value}
        if not changed:
            summary.skipped += 1
            await session.rollback()
            continue
        for key, value in changed.items():
            setattr(item, key, value)
        await session.commit()
        summary.updated += 1
    return summary
