from pathlib import Path
from typing import get_args
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import Database
from app.catalog import FORMATS, Category, Status
from app.models import Item
from app.schemas.item import ItemFilters, ItemFormat
from app.services.catalog_files import GDRIVE
from app.services.catalog_query import query_catalog, read_item_detail
from app.web.markdown import render_markdown

WEB_ROOT = Path(__file__).parent
templates = Jinja2Templates(directory=WEB_ROOT / "templates")
router = APIRouter(prefix="/ui", include_in_schema=False)

CATEGORY_LABELS = {
    Category.tecnico: "Técnico", Category.ficcao: "Ficção", Category.nao_ficcao: "Não ficção",
    Category.artigo: "Artigo", Category.referencia: "Referência", Category.diversao: "Diversão",
}
STATUS_LABELS = {
    Status.quero_ler: "Quero ler", Status.lendo: "Lendo", Status.lido: "Lido", Status.abandonado: "Abandonado",
}
HTML_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Vary": "HX-Request, HX-History-Restore-Request",
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
}


def _filters(request: Request) -> ItemFilters:
    # Campos vazios do formulário representam ausência do filtro só na UI.
    return ItemFilters.model_validate({
        key: value for key, value in request.query_params.items() if value.strip()
    })


def _with_filters(path: str, params: ItemFilters) -> str:
    query = params.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    return f"{path}?{urlencode(query)}" if query else path


def _render(
    request: Request, template: str, context: dict, status_code: int = 200, **headers: str,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name=template,
        context={**context, "categories": CATEGORY_LABELS, "statuses": STATUS_LABELS},
        status_code=status_code,
        headers={**HTML_HEADERS, **headers},
    )


@router.get("", response_class=HTMLResponse)
async def web_catalog(request: Request, session: Database) -> HTMLResponse:
    params = ItemFilters()
    results = None
    error = None
    status_code = 200
    try:
        params = _filters(request)
        results = await query_catalog(session, params)
    except ValidationError:
        error, status_code = "Um filtro ou número de página é inválido. Revise a consulta.", 422
    except (SQLAlchemyError, OSError):
        error, status_code = "Não foi possível consultar o catálogo. Tente novamente.", 503

    catalog_path = request.url_for("web_catalog").path
    pages = max(1, (results.total + params.page_size - 1) // params.page_size) if results else 1

    def page_url(page: int) -> str:
        return _with_filters(catalog_path, params.model_copy(update={"page": page}))

    def item_url(item_id: UUID) -> str:
        return _with_filters(request.url_for("web_item", item_id=item_id).path, params)

    fragment = (
        request.headers.get("HX-Request") == "true"
        and request.headers.get("HX-History-Restore-Request") != "true"
    )
    return _render(
        request, "_catalog_panel.html" if fragment else "catalog.html",
        {
            "catalog_path": catalog_path, "filters": params, "results": results, "error": error,
            "pages": pages, "page_url": page_url, "item_url": item_url,
        },
        status_code,
        **({"HX-Push-Url": page_url(params.page) if not error else "false"} if fragment else {}),
    )


@router.get("/items/new", response_class=HTMLResponse)
async def web_new_item(request: Request) -> HTMLResponse:
    return _render(request, "item_new.html", {
        "item_formats": get_args(ItemFormat),
        "upload_extensions": FORMATS.keys(),
    })


@router.get("/sync", response_class=HTMLResponse)
async def web_sync(request: Request) -> HTMLResponse:
    return _render(request, "sync.html", {})


@router.get("/items/{item_id}", response_class=HTMLResponse)
async def web_item(item_id: str, request: Request, session: Database) -> HTMLResponse:
    try:
        params = _filters(request)
    except ValidationError:
        params = ItemFilters()
    back_url = _with_filters(request.url_for("web_catalog").path, params)
    item = None
    error = None
    status_code = 200
    try:
        row = await session.get(Item, UUID(item_id))
        if row is not None:
            item = await read_item_detail(session, row)
        else:
            error, status_code = "Item não encontrado.", 404
    except ValueError:
        error, status_code = "Item não encontrado.", 404
    except (SQLAlchemyError, OSError):
        error, status_code = "Não foi possível consultar este item. Tente novamente.", 503

    review_html = None
    download_url = None
    if item is not None:
        if item.review_cache and item.review_cache.strip():
            review_html = await run_in_threadpool(render_markdown, item.review_cache)
        if item.storage_driver == GDRIVE and item.storage_ref:
            download_url = request.url_for("download_item", item_id=item.id).path
    return _render(request, "item_detail.html", {
        "item": item, "error": error, "back_url": back_url, "review_html": review_html, "download_url": download_url,
    }, status_code)
