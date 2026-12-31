import asyncio
import subprocess
from decimal import Decimal
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.reviews_git import ReviewsGit, SavedReview, parse_review


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout.strip()


def git_init(path):
    git(path, "init")
    git(path, "config", "user.name", "AcervoLegal Test")
    git(path, "config", "user.email", "test@example.invalid")


@pytest.fixture
def review_client(test_db_url, test_dsn, tmp_path):
    git_init(tmp_path)
    git(tmp_path, "commit", "--allow-empty", "-m", "base para testes")
    item_id = uuid4()

    async def query(sql, *args, fetch=False):
        connection = await asyncpg.connect(test_dsn)
        try:
            if fetch:
                return await connection.fetchrow(sql, *args)
            return await connection.execute(sql, *args)
        finally:
            await connection.close()

    asyncio.run(query(
        "INSERT INTO items (id, title, category, total_pages) VALUES ($1, $2, 'artigo', 200)",
        item_id, "Órbita de Cálculo",
    ))
    app = create_app(Settings(
        _env_file=None, database_url=test_db_url, reviews_repo_path=tmp_path, reviews_auto_commit=False,
    ))
    try:
        with TestClient(app) as client:
            yield client, tmp_path, item_id, query
    finally:
        asyncio.run(query("DELETE FROM items WHERE id = $1", item_id))


def test_initialize_update_and_sync_reviews(review_client):
    client, root, item_id, query = review_client
    initial_head = git(root, "rev-parse", "HEAD")
    response = client.post(f"/items/{item_id}/init-review")
    assert response.status_code == 200, response.text
    review = response.json()
    assert review["review_md_path"] == f"artigos/orbita-de-calculo-{item_id}.md"
    path = root / review["review_md_path"]
    assert path.read_text() == review["content"]
    document = parse_review(review["content"])
    assert document.item_id == item_id
    assert document.metadata["status"] == "quero_ler"

    # Um cabeçalho editado no Obsidian não deve ser reformatado pelo PUT.
    header = document.header.replace("author:", "# comentário do Obsidian\nauthor:").replace("\n", "\r\n")
    path.write_bytes((header + document.body).encode())
    response = client.put(
        f"/items/{item_id}/review", content="Corpo via Markdown.\n",
        headers={"Content-Type": "text/markdown; charset=utf-8"},
    )
    assert response.status_code == 200, response.text
    assert path.read_bytes().decode() == header + "Corpo via Markdown.\n"
    response = client.put(f"/items/{item_id}/review", json={"content": "Corpo via JSON."})
    assert response.status_code == 200
    assert response.json()["content"] == header + "Corpo via JSON."
    row = asyncio.run(query("SELECT review_cache FROM items WHERE id = $1", item_id, fetch=True))
    assert row["review_cache"] == "Corpo via JSON."

    text = f"""---
acervo_id: "{item_id}"
status: lendo
progress_page: 51
rating: 8.7
tags:
  - matematica
---
Texto externo com astrolábio.
"""
    path.write_text(text, encoding="utf-8")
    response = client.post("/sync/reviews")
    assert response.status_code == 200
    assert response.json() == {"checked": 1, "updated": 1, "skipped": 0, "errors": []}
    row = asyncio.run(query("""
        SELECT status, progress_page, progress_percent, rating, tags, review_md_path, review_cache,
               search_vector @@ plainto_tsquery('portuguese', 'astrolábio') AS indexed
        FROM items WHERE id = $1
        """, item_id, fetch=True))
    assert dict(row) == {
        "status": "lendo", "progress_page": 51, "progress_percent": Decimal("25.50"),
        "rating": Decimal("8.7"), "tags": ["matematica"], "review_md_path": review["review_md_path"],
        "review_cache": "Texto externo com astrolábio.\n", "indexed": True,
    }
    assert client.post("/sync/reviews").json()["skipped"] == 1
    assert client.post(f"/items/{item_id}/init-review").json()["content"] == text
    assert git(root, "rev-parse", "HEAD") == initial_head
    assert git(root, "diff", "--cached", "--name-only") == ""


def test_sync_reports_errors_and_reattaches_renamed_review(review_client):
    client, root, item_id, _ = review_client
    entry = client.post(f"/items/{item_id}/init-review").json()
    old_path = root / entry["review_md_path"]
    renamed = old_path.with_name("renomeado-pelo-obsidian.md")
    old_path.rename(renamed)
    duplicate = root / "duplicata.md"
    duplicate.write_text(entry["content"])
    (root / "sem-vinculo.md").write_text("# Nota solta")
    (root / "invalido.md").write_text("---\nacervo_id: [\n---\n")
    hidden = root / ".obsidian"
    hidden.mkdir()
    (hidden / "ignorado.md").write_text("arquivo de configuração")
    result = client.post("/sync/reviews").json()
    assert result["checked"] == 4
    assert result["updated"] == 0
    assert result["skipped"] == 1
    assert {error["path"] for error in result["errors"]} == {
        renamed.relative_to(root).as_posix(), "duplicata.md", "invalido.md",
    }
    duplicate.unlink()
    assert client.post("/sync/reviews").json()["updated"] == 1
    result = client.put(f"/items/{item_id}/review", json={"content": "Resenha renomeada."}).json()
    assert result["review_md_path"] == renamed.relative_to(root).as_posix()
    assert renamed.read_text().endswith("Resenha renomeada.")


def test_review_git_autocommit_only_commits_linked_file(tmp_path):
    git_init(tmp_path)
    reviews = tmp_path / "resenhas"
    reviews.mkdir()
    unrelated = tmp_path / "nao-incluir.txt"
    unrelated.write_text("mudança em andamento")
    git(tmp_path, "add", unrelated.name)
    document = parse_review("---\nacervo_id: null\n---\nCorpo\n")
    (reviews / "teste.md").write_text(document.text)
    store = ReviewsGit(reviews, auto_commit=True)
    assert store.commit(SavedReview("teste.md", document, True)) is None
    assert git(tmp_path, "show", "--pretty=format:", "--name-only", "HEAD") == "resenhas/teste.md"
    assert git(tmp_path, "diff", "--cached", "--name-only") == "nao-incluir.txt"
