import asyncio
from uuid import UUID, uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.reviews_git import parse_review


@pytest.fixture
def catalog(test_db_url, test_dsn, tmp_path):
    settings = Settings(_env_file=None, database_url=test_db_url, reviews_repo_path=tmp_path)
    ids = []

    async def clean_up():
        connection = await asyncpg.connect(test_dsn)
        try:
            await connection.execute("DELETE FROM items WHERE id = ANY($1::uuid[])", ids)
        finally:
            await connection.close()

    try:
        with TestClient(create_app(settings)) as client:
            def create(**values):
                response = client.post("/items", json={"title": "Item de teste", "category": "tecnico", **values})
                assert response.status_code == 201, response.text
                item = response.json()
                ids.append(UUID(item["id"]))
                return item

            yield client, create, tmp_path
    finally:
        asyncio.run(clean_up())


def test_create_manual_item_and_validate_fields(catalog):
    client, create, _ = catalog
    for invalid in [
        {"title": "Sem categoria"},
        {"title": "   ", "category": "ficcao"},
        {"title": "A", "category": "fantasia"},
        {"title": "A", "category": "ficcao", "format": "exe"},
        {"title": "A", "category": "ficcao", "total_pages": 50, "progress_page": 51},
        {"title": "A", "category": "ficcao", "storage_ref": "forjado"},
    ]:
        assert client.post("/items", json=invalid).status_code == 422
    item = create(title="  Item manual  ", author="  ", format="epub", total_pages=120)
    assert item["title"] == "Item manual"
    assert item["author"] is None
    assert item["status"] == "quero_ler"
    assert item["format"] == "epub"
    assert item["storage_ref"] is None
    assert client.get(f"/items/{item['id']}/file").status_code == 404
    assert client.put(f"/items/{item['id']}/review", json={"content": "Teste."}).status_code == 409
    assert client.get(f"/items/{uuid4()}").status_code == 404


def test_search_in_review_with_portuguese_rank_pagination_and_filters(catalog):
    client, create, _ = catalog
    marker = f"teste{uuid4().hex}"
    higher = create(title=f"Instrumentos {marker}", category="tecnico", rating=9.2, tags=[marker])
    body_only = create(title="Caderno", category="artigo", status="lendo", rating=8.4, tags=[marker])
    item_id = body_only["id"]
    assert client.post(f"/items/{item_id}/init-review").status_code == 200
    review_body = f"Instrumentos {marker} aparecem apenas na resenha."
    assert client.put(f"/items/{item_id}/review", json={"content": review_body}).status_code == 200

    # Busca pelo singular, embora ambos os documentos contenham o plural.
    query = f"instrumento {marker}"
    response = client.get("/items", params={"q": query, "page_size": 1})
    assert response.status_code == 200, response.text
    page = response.json()
    assert (page["total"], page["page"], page["page_size"]) == (2, 1, 1)
    assert [item["id"] for item in page["items"]] == [higher["id"]]
    second = client.get("/items", params={"q": query, "page": 2, "page_size": 1}).json()
    assert [item["id"] for item in second["items"]] == [item_id]
    assert "review_cache" not in second["items"][0]

    filters = {"category": "artigo", "status": "lendo", "tag": marker, "min_rating": 8.3}
    filtered = client.get("/items", params={"q": query, **filters}).json()
    assert filtered["total"] == 1 and filtered["items"][0]["id"] == item_id
    assert client.get("/items", params={**filters, "min_rating": 8.5}).json()["total"] == 0
    assert client.get("/items", params={**filters, "tag": f"{marker}faltando"}).json()["total"] == 0
    assert client.get("/items", params={"page_size": 101}).status_code == 422


def test_patch_preserves_review_and_get_item_includes_quotes(catalog):
    client, create, root = catalog
    item = create(title="Leitura inicial", category="ficcao", total_pages=80)
    item_id = item["id"]
    response = client.post(f"/items/{item_id}/init-review").json()
    path = root / response["review_md_path"]
    document = parse_review(response["content"])
    body = "\n## Resenha\r\n\r\nTexto que deve ficar intacto.\n"
    path.write_bytes((document.header.replace("tags: []", "tags: [editada-localmente]\naliases: [Minha nota]") + body).encode())

    response = client.patch(f"/items/{item_id}", json={
        "title": "Leitura em andamento", "author": "Autora", "rating": 9.1,
        "progress_page": 25, "status": "lendo",
    })
    assert response.status_code == 200, response.text
    item = response.json()
    assert (item["progress_page"], item["progress_percent"], item["rating"]) == (25, 31.25, 9.1)
    assert item["tags"] == []
    assert item["review_cache"] == body
    after = parse_review(path.read_bytes().decode())
    assert after.body == body
    assert after.metadata["rating"] == 9.1
    assert after.metadata["status"] == "lendo"
    assert after.metadata["title"] == "Leitura em andamento"
    assert after.metadata["author"] == "Autora"
    assert after.metadata["progress_percent"] == 31.25
    assert after.metadata["aliases"] == ["Minha nota"]
    assert after.metadata["tags"] == ["editada-localmente"]
    assert after.item_id == UUID(item_id)

    assert client.patch(f"/items/{item_id}", json={"progress_page": 81}).status_code == 422
    assert client.patch(f"/items/{item_id}", json={"status": None}).status_code == 422
    assert client.patch(f"/items/{item_id}", json={"title": None}).status_code == 422
    assert client.patch(f"/items/{item_id}", json={"progress_percent": 101}).status_code == 422
    changed = client.patch(f"/items/{item_id}", json={"rating": None, "progress_percent": 35}).json()
    assert changed["rating"] is None and changed["progress_percent"] == 35

    quotation = client.post(f"/items/{item_id}/quotes", json={
        "page": 25, "content": "Uma frase de teste.", "note": "Comentário pessoal.",
    })
    assert quotation.status_code == 201, quotation.text
    assert quotation.json()["page"] == 25
    assert client.post(f"/items/{item_id}/quotes", json={"content": " "}).status_code == 422
    assert client.post(f"/items/{uuid4()}/quotes", json={"content": "Inexistente."}).status_code == 404
    item = client.get(f"/items/{item_id}").json()
    assert item["quotes"] == [quotation.json()]
    assert item["review_md_path"] == path.relative_to(root).as_posix()
    assert item["review_cache"] == body
