from sqlalchemy import func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Item, Quote
from app.schemas.item import ItemDetail, ItemFilters, ItemPage, ItemRead
from app.schemas.quote import QuoteRead


async def query_catalog(session: AsyncSession, params: ItemFilters) -> ItemPage:
    filters = []
    order = [Item.created_at.desc(), Item.id]
    if params.category is not None:
        filters.append(Item.category == params.category)
    if params.status is not None:
        filters.append(Item.status == params.status)
    if params.tag is not None:
        filters.append(Item.tags.contains([params.tag]))
    if params.min_rating is not None:
        filters.append(Item.rating >= params.min_rating)
    if params.q and (query := params.q.strip()):
        terms = func.plainto_tsquery(literal_column("'pg_catalog.portuguese'::regconfig"), query)
        filters.append(Item.search_vector.bool_op("@@")(terms))
        order.insert(0, func.ts_rank(Item.search_vector, terms).desc())
    total = await session.scalar(select(func.count()).select_from(Item).where(*filters))
    items = await session.scalars(
        select(Item)
        .where(*filters)
        .order_by(*order)
        .offset((params.page - 1) * params.page_size)
        .limit(params.page_size)
    )
    return ItemPage(
        items=[ItemRead.model_validate(item) for item in items],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


async def read_item_detail(session: AsyncSession, item: Item, warning: str | None = None) -> ItemDetail:
    quotes = await session.scalars(
        select(Quote).where(Quote.item_id == item.id).order_by(Quote.created_at, Quote.id)
    )
    metadata = ItemRead.model_validate(item).model_dump()
    return ItemDetail(
        **metadata,
        review_cache=item.review_cache,
        quotes=[QuoteRead.model_validate(quote) for quote in quotes],
        git_warning=warning,
    )
