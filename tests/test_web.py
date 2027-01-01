import asyncio
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import asyncpg
from fastapi.testclient import TestClient

from app.api.dependencies import get_drive
from app.catalog import Category
from app.config import Settings
from app.database import get_session
from app.main import create_app
from app.services.reviews_git import parse_review
from app.services.storage.gdrive import FOLDER_MIME
from app.web.markdown import render_markdown


class HTML(HTMLParser):
    def __init__(self, payload):
        super().__init__()
        self.elements = []
        self.feed(payload)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def find(self, tag, **attrs):
        return [entry for name, entry in self.elements if name == tag and attrs.items() <= entry.items()]


def test_web_catalog_search_filters_pagination_and_back_link(catalog):
    client, create, _ = catalog
    tag = f"web{uuid4().hex}"
    criteria = {"category": "artigo", "status": "lendo", "tags": [tag], "rating": 8}
    title_match = create(title="Instrumentos no título", **criteria)
    body_match = create(title="Caderno individual", **criteria)
    create(title="Instrumentos sem a categoria ou nota", tags=[tag], rating=5)

    assert client.post(f"/items/{body_match['id']}/init-review").status_code == 200
    assert client.put(f"/items/{body_match['id']}/review", json={
        "content": "Somente na resenha: instrumentos de trabalho.",
    }).status_code == 200
    query = {"q": "instrumento", "category": "artigo", "status": "lendo", "min_rating": "7.5", "tag": tag, "page_size": "1"}

    response = client.get("/ui", params=query)
    assert response.status_code == 200
    html = HTML(response.text)
    assert html.find("section", id="catalog-panel", **{"hx-push-url": "true"})
    next_link, = html.find("a", rel="next")
    assert parse_qs(urlsplit(next_link["href"]).query) == {key: [val] for key, val in {**query, "page": "2"}.items()}
    assert next_link["hx-get"] == next_link["href"]
    assert f"/ui/items/{title_match['id']}" in response.text
    assert f"/ui/items/{body_match['id']}" not in response.text

    fragment = client.get(next_link["href"], headers={"HX-Request": "true"})
    assert fragment.status_code == 200
    assert fragment.headers["hx-push-url"] == next_link["href"]
    assert "HX-History-Restore-Request" in fragment.headers["vary"]
    assert "<!doctype html>" not in fragment.text
    assert "Página 2 de 2" in fragment.text
    assert HTML(fragment.text).find("input", name="q", value="instrumento")
    detail_href, = [a["href"] for a in HTML(fragment.text).find("a") if a["href"].startswith(f"/ui/items/{body_match['id']}")]
    detail = client.get(detail_href)
    assert "Somente na resenha: instrumentos de trabalho." in detail.text
    assert HTML(detail.text).find("a", href=next_link["href"], **{"class": "back-link"})

    restored = client.get(next_link["href"], headers={"HX-Request": "true", "HX-History-Restore-Request": "true"})
    assert "<!doctype html>" in restored.text
    assert f"/ui/items/{body_match['id']}" in restored.text
    assert "Nenhum item corresponde" in client.get("/ui", params={"tag": f"{tag}-ausente"}).text


def test_web_detail_escapes_item_and_quotes_and_links_only_drive_files(catalog, test_dsn):
    client, create, _ = catalog
    item = create(title="Título <em>literal</em>", author="Autora", total_pages=120, progress_page=30, tags=["teoria"])
    item_id = item["id"]
    assert client.post(f"/items/{item_id}/init-review").status_code == 200
    assert client.put(f"/items/{item_id}/review", json={"content": "**Boa leitura.**\n\n<b>HTML cru</b>"}).status_code == 200
    assert client.post(f"/items/{item_id}/quotes", json={
        "content": "Citação <em>literal</em>", "page": 30, "note": "Nota do leitor",
    }).status_code == 201
    response = client.get(f"/ui/items/{item_id}")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert "Título &lt;em&gt;literal&lt;/em&gt;" in response.text
    assert "Citação &lt;em&gt;literal&lt;/em&gt;" in response.text
    assert "<strong>Boa leitura.</strong>" in response.text
    assert "&lt;b&gt;HTML cru&lt;/b&gt;" in response.text
    assert HTML(response.text).find("span", **{"data-reading-page": None})
    assert "de 120" in response.text
    assert "25.0%" in response.text
    assert "Sem arquivo vinculado" in response.text
    download = f"/items/{item_id}/file"
    assert not HTML(response.text).find("a", href=download)

    async def attach_drive_file():
        db = await asyncpg.connect(test_dsn)
        try:
            await db.execute("UPDATE items SET storage_driver = 'gdrive', storage_ref = $1 WHERE id = $2",
                             f"fake-{item_id}", UUID(item_id))
        finally:
            await db.close()

    asyncio.run(attach_drive_file())
    assert HTML(client.get(f"/ui/items/{item_id}").text).find("a", href=download)
    assert client.get(f"/ui/items/{uuid4()}").status_code == 404
    assert client.get("/ui/items/sem-uuid").status_code == 404


def test_markdown_sanitizer_does_not_allow_raw_html_or_unsafe_links():
    content = render_markdown(
        "## Título\n\n**Markdown**\n\n"
        "<em id='raw'>HTML literal</em>\n\n"
        "[Destinação insegura](javascript:invalido) [Site](https://example.invalid)\n\n"
        "![Sem recurso remoto](https://example.invalid/externa.png)\n\n"
        "```html\n<em>código</em>\n```"
    )
    html = HTML(content)
    assert html.find("h2") and html.find("strong") and html.find("code")
    assert not html.find("em") and not html.find("img")
    assert "&lt;em&gt;código&lt;/em&gt;" in content
    assert html.find("a", href="https://example.invalid", rel="noopener noreferrer")
    assert [a["href"] for a in html.find("a") if "href" in a] == ["https://example.invalid"]


def test_web_assets_and_catalog_errors(catalog):
    client, _, _ = catalog
    assets = client.get("/ui/static/htmx.min.js")
    assert assets.status_code == 200 and "2.0.11" in assets.text
    assert client.get("/ui/static/style.css").status_code == 200
    assert client.get("/ui/static/reading.js").status_code == 200
    response = client.get("/ui", params={"min_rating": "12"}, headers={"HX-Request": "true"})
    assert response.status_code == 422 and response.headers["hx-push-url"] == "false"
    assert "Um filtro ou número de página é inválido" in response.text


def test_web_catalog_renders_database_failure_without_internal_details():
    class UnavailablePostgres:
        async def scalar(self, _query):
            raise ConnectionRefusedError("Detalhes internos da conexão.")

    app = create_app(Settings(_env_file=None))
    app.dependency_overrides[get_session] = UnavailablePostgres
    with TestClient(app) as client:
        response = client.get("/ui")
    assert response.status_code == 503 and "Não foi possível consultar o catálogo" in response.text
    assert "Detalhes internos" not in response.text


def test_web_reading_form_uses_the_existing_patch_route(catalog):
    client, create, _ = catalog
    item = create(total_pages=80)
    item_id = item["id"]
    detail_url = f"/ui/items/{item_id}"
    api_url = f"/items/{item_id}"
    document = HTML(client.get(detail_url).text)
    assert document.find("form", id="reading-form", action=api_url)
    assert document.find("input", name="progress_page", value="0", max="80")
    assert document.find("input", name="progress_percent", step="0.01")
    assert document.find("input", name="rating", step="0.1")
    response = client.patch(api_url, json={"status": "lendo", "progress_page": 20, "rating": 8.5})
    assert response.status_code == 200
    page = client.get(detail_url)
    assert "25.0%" in page.text
    assert HTML(page.text).find("option", value="lendo", selected=None)
    assert HTML(page.text).find("input", name="rating", value="8.5")


def test_web_new_item_has_two_forms_before_the_item_detail_route():
    with TestClient(create_app(Settings(_env_file=None))) as client:
        response = client.get("/ui/items/new")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        html = HTML(response.text)
        assert html.find("form", id="manual-item-form", method="post", action="/items")
        assert html.find("form", id="upload-item-form", method="post", action="/items/upload",
                         enctype="multipart/form-data")
        assert html.find("input", name="file", type="file", required=None)
        assert len(html.find("input", name="total_pages", type="number")) == 1
        for category in Category:
            assert len(html.find("option", value=category.value)) == 2
        assert html.find("a", href="/ui/items/new")
        assert html.find("script", src="/ui/static/create.js")
        assert client.get("/ui/static/create.js").status_code == 200
        assert "/ui/items/new" not in client.get("/openapi.json").json()["paths"]


def test_web_manual_entry_appears_in_detail_and_search(catalog):
    client, create, _ = catalog
    assert client.post("/items", json={"category": "artigo"}).status_code == 422
    assert client.post("/items", json={"title": "Título", "category": "invalida"}).status_code == 422

    marker = f"manual{uuid4().hex}"
    item = create(title=f"Referência {marker}", category="referencia", author="Autora",
                  format="epub", total_pages=80, tags=["documentacao", "leitura"])
    detail_url = f"/ui/items/{item['id']}"
    detail = client.get(detail_url)
    assert detail.status_code == 200
    assert item["title"] in detail.text and "Autora" in detail.text
    assert "Sem arquivo vinculado" in detail.text
    assert len(HTML(client.get("/ui", params={"q": marker}).text).find("a", href=f"{detail_url}?q={marker}")) == 1
    assert item["total_pages"] == 80 and item["tags"] == ["documentacao", "leitura"]


def test_web_upload_entry_is_searchable_and_duplicate_is_not_resent(catalog, fake_drive, test_dsn):
    client, _, _ = catalog
    client.app.dependency_overrides[get_drive] = lambda: fake_drive
    marker = f"upload{uuid4().hex}"
    form = {"title": f"Arquivo {marker}", "category": "ficcao", "author": "Autor", "tags": ["ficcao", "leitura"]}
    payload = f"Arquivo de teste {marker}".encode()
    files = {"file": ("relato.txt", payload, "text/plain")}

    async def clean_up():
        connection = await asyncpg.connect(test_dsn)
        try:
            await connection.execute("DELETE FROM items WHERE storage_ref LIKE $1", f"{fake_drive.scope}-%")
        finally:
            await connection.close()

    try:
        invalid = client.post("/items/upload", data={**form, "category": "invalida"}, files=files)
        assert invalid.status_code == 422
        assert fake_drive.upload_count == 0

        created = client.post("/items/upload", data=form, files=files)
        assert created.status_code == 201
        item = created.json()
        assert item["tags"] == ["ficcao", "leitura"]
        assert fake_drive.data[item["storage_ref"]] == payload
        detail_url = f"/ui/items/{item['id']}"
        detail = client.get(detail_url)
        assert detail.status_code == 200
        assert HTML(detail.text).find("a", href=f"/items/{item['id']}/file")
        assert HTML(client.get("/ui", params={"q": marker}).text).find("a", href=f"{detail_url}?q={marker}")

        duplicate = client.post("/items/upload", data=form, files=files)
        assert duplicate.status_code == 409
        assert fake_drive.upload_count == 1
        assert client.get("/items", params={"q": marker}).json()["total"] == 1
    finally:
        asyncio.run(clean_up())


def test_catalog_pagination_outside_the_result_and_validation_limits(catalog):
    client, create, _ = catalog
    marker = f"limite{uuid4().hex}"
    create(title=marker)
    query = {"q": marker, "page": 2, "page_size": 1}
    response = client.get("/items", params=query)
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 1, "page": 2, "page_size": 1}
    page = client.get("/ui", params=query)
    assert page.status_code == 200 and "Não há itens nesta página" in page.text
    assert HTML(page.text).find("a", href=f"/ui?q={marker}&page_size=1")

    for invalid in ({"page": 0}, {"page": 2_147_483_648}, {"page_size": 0}, {"page_size": 101}):
        assert client.get("/items", params=invalid).status_code == 422
        html_error = client.get("/ui", params=invalid, headers={"HX-Request": "true"})
        assert html_error.status_code == 422
        assert "Um filtro ou número de página é inválido." in html_error.text


def test_web_detail_actions_use_existing_endpoints(catalog):
    client, create, root = catalog
    item = create(title="Uma resenha de teste", category="artigo")
    api = f"/items/{item['id']}"
    ui = f"/ui/items/{item['id']}"
    response = client.get(ui)
    html = HTML(response.text)
    assert html.find("form", id="init-review-form", action=f"{api}/init-review", method="post")
    assert html.find("form", id="quote-form", action=f"{api}/quotes", method="post")
    assert html.find("textarea", name="content", required=None)
    assert html.find("script", src="/ui/static/item_actions.js")

    initialized = client.post(f"{api}/init-review")
    assert initialized.status_code == 200
    path = initialized.json()["review_md_path"]
    assert parse_review((root / path).read_text(encoding="utf-8")).metadata["title"] == item["title"]
    assert client.post(f"{api}/quotes", json={"content": " ", "page": 7, "note": "rascunho"}).status_code == 422
    quote = client.post(f"{api}/quotes", json={"content": "<b>Trecho</b>", "page": 7})
    assert quote.status_code == 201
    detail = client.get(ui).text
    assert "Iniciar resenha (.md)" not in detail
    assert path in detail and "&lt;b&gt;Trecho&lt;/b&gt;" in detail and "Página 7" in detail
    assert "<b>Trecho</b>" not in (root / path).read_text(encoding="utf-8")


def test_web_sync_panel_uses_existing_endpoints_and_reports_both_summaries(catalog, fake_drive):
    client, create, root = catalog
    client.app.dependency_overrides[get_drive] = lambda: fake_drive
    item = create(title="Nota para sincronizar")
    entry = client.post(f"/items/{item['id']}/init-review").json()
    with (root / entry["review_md_path"]).open("a", encoding="utf-8") as document:
        document.write("\nNova linha externa.\n")

    # O formato não suportado fornece um erro sem gravar nada no Drive.
    fake_drive.children[fake_drive.ref("tecnico")] = [
        {"id": fake_drive.ref("nested"), "mimeType": FOLDER_MIME, "name": "subpasta"},
    ]
    fake_drive.children[fake_drive.ref("nested")] = [
        {"id": fake_drive.ref("unsupported"), "mimeType": "application/octet-stream", "name": "arquivo.invalid"},
    ]
    response = client.get("/ui/sync")
    assert response.status_code == 200
    html = HTML(response.text)
    assert html.find("a", href="/ui/sync")
    assert html.find("form", action="/sync/drive", method="post", **{"data-sync-form": None})
    assert html.find("form", action="/sync/reviews", method="post", **{"data-sync-form": None})
    assert html.find("script", src="/ui/static/sync.js")
    assert "/ui/sync" not in client.get("/openapi.json").json()["paths"]

    reviews = client.post("/sync/reviews")
    assert reviews.status_code == 200
    assert reviews.json() == {"checked": 1, "updated": 1, "skipped": 0, "errors": []}
    drive = client.post("/sync/drive")
    assert drive.status_code == 200
    summary = drive.json()
    assert summary["checked"] == 1 and summary["added"] == summary["skipped_duplicate"] == 0
    assert len(summary["errors"]) == 1 and summary["errors"][0]["path"].endswith("/arquivo.invalid")
