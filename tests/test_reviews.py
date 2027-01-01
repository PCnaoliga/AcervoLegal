import asyncio
import os
import subprocess
from decimal import Decimal
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.reviews_git import ReviewError, ReviewsGit, SavedReview, parse_review, slugify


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


@pytest.mark.parametrize(("title", "slug"), [
    ("  Ação: Órbita & Café!  ", "acao-orbita-cafe"),
    ("a", "a"),
    ("?!", "item"),
    ("", "item"),
    ("a" * 79 + " b", "a" * 79),
])
def test_slugify_handles_accents_punctuation_and_short_titles(title, slug):
    assert slugify(title) == slug


def test_sync_skips_unlinked_yaml_and_reports_invalid_utf8_and_invalid_yaml_values(review_client):
    client, root, item_id, _ = review_client
    (root / "sem-id.md").write_text("---\ntitle: Sem identificador\n---\nTexto\n", encoding="utf-8")
    (root / "yaml-invalido.md").write_text("---\nacervo_id: 2026-99-01\n---\n", encoding="utf-8")
    (root / "id-invalido.md").write_text("---\nacervo_id: nao-e-uuid\n---\n", encoding="utf-8")
    (root / "utf8-invalido.md").write_bytes(f"---\nacervo_id: {item_id}\n---\n".encode() + b"\xff")
    (root / "sem-fechamento.md").write_text(f"---\nacervo_id: {item_id}\n", encoding="utf-8")
    response = client.post("/sync/reviews")
    assert response.status_code == 200
    data = response.json()
    assert (data["checked"], data["skipped"], data["updated"]) == (5, 1, 0)
    assert {entry["path"] for entry in data["errors"]} == {
        "yaml-invalido.md", "id-invalido.md", "utf8-invalido.md", "sem-fechamento.md",
    }
    assert "UTF-8" in next(entry["message"] for entry in data["errors"] if entry["path"] == "utf8-invalido.md")
    assert str(root) not in response.text
    assert client.get(f"/items/{item_id}").json()["review_cache"] is None


def test_review_files_do_not_follow_links_or_read_special_files(tmp_path):
    root = tmp_path / "resenhas"
    root.mkdir()
    external = tmp_path / "externo"
    external.mkdir()
    note = external / "nota.md"
    note.write_text("---\nacervo_id: null\n---\nTexto externo\n", encoding="utf-8")
    fifo = root / "entrada.md"
    os.mkfifo(fifo)
    (root / "link.md").symlink_to(note)
    (root / "pasta").symlink_to(external, target_is_directory=True)
    (root / "ciclo").symlink_to("ciclo")
    # Um nome que não é UTF-8 não pode chegar ao banco ou ao JSON de erros.
    fd = os.open(os.fsencode(root) + b"/nome-\xff.md", os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(fd)
    store = ReviewsGit(root, auto_commit=False)
    document = parse_review("---\nacervo_id: null\n---\nNão deve gravar.\n")
    for invalid in (str(note), "../externo/nota.md", "pasta/nota.md", "link.md", "ciclo/nota.md", "entrada.md"):
        with pytest.raises(ReviewError) as error:
            store.read(invalid)
        assert str(tmp_path) not in str(error.value)
        with pytest.raises(ReviewError):
            store._write(invalid, document)
    with pytest.raises(ReviewError):
        store._write("pasta/nova.md", document, create_only=True)
    assert not (external / "nova.md").exists()
    assert note.read_text(encoding="utf-8").endswith("Texto externo\n")
    assert store.paths() == ["entrada.md"]


def test_legacy_absolute_review_path_is_not_exposed_by_api_or_ui(review_client):
    client, root, item_id, query = review_client
    outside = str(root.parent / "externa.md")
    asyncio.run(query("UPDATE items SET review_md_path = $1 WHERE id = $2", outside, item_id))
    detail = client.get(f"/items/{item_id}")
    assert detail.status_code == 200 and detail.json()["review_md_path"] is None
    assert outside not in detail.text
    web = client.get(f"/ui/items/{item_id}")
    assert web.status_code == 200 and outside not in web.text
    response = client.post(f"/items/{item_id}/init-review")
    assert response.status_code == 409
    assert response.json() == {"detail": "Caminho de resenha inválido."}
    assert outside not in response.text


def test_review_write_rejects_directory_swapped_for_link(tmp_path, monkeypatch):
    root = tmp_path / "resenhas"
    category = root / "ficcao"
    category.mkdir(parents=True)
    external = tmp_path / "externo"
    external.mkdir()
    store = ReviewsGit(root, auto_commit=False)
    opened = os.open
    swapped = False

    def swap_before_open(path, flags, *args, **kwargs):
        nonlocal swapped
        if path == "ficcao" and not swapped:
            category.rename(root / "anterior")
            category.symlink_to(external, target_is_directory=True)
            swapped = True
        return opened(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap_before_open)
    document = parse_review("---\nacervo_id: null\n---\nCorpo\n")
    with pytest.raises(ReviewError):
        store._write("ficcao/nota.md", document, create_only=True)
    assert swapped and list(external.iterdir()) == []
