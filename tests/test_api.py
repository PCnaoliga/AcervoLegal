import asyncio
import os
import subprocess
import sys
from hashlib import sha256
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from app.api.dependencies import get_drive
from app.catalog import CATEGORY_FOLDERS, Category
from app.config import Settings
from app.main import create_app
from app.services.storage.base import StorageNotFound
from app.services.storage.gdrive import FOLDER_MIME, CategoryFolder


def test_swagger_exposes_all_three_routes():
    with TestClient(create_app()) as client:
        assert client.get("/docs").status_code == 200
        assert set(client.get("/openapi.json").json()["paths"]) == {
            "/items/upload", "/items/{item_id}/file", "/sync/drive",
        }


@pytest.fixture
def test_db_url():
    url = os.environ.get("ACERVO_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Configure ACERVO_TEST_DATABASE_URL para testar com PostgreSQL.")
    if not (make_url(url).database or "").endswith("_test"):
        pytest.fail("Use um banco dedicado com nome terminado em _test.")
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env={**os.environ, "DATABASE_URL": url},
        check=True,
    )
    return url


class FakeDrive:
    def __init__(self):
        self.scope = uuid4().hex
        self.data = {}
        self.children = {}
        self.upload_count = 0
        self.downloads = []

    def ref(self, label):
        return f"{self.scope}-{label}"

    async def category_folders(self):
        return {
            category: CategoryFolder(self.ref(name), f"/AcervoLegal/{name}")
            for category, name in CATEGORY_FOLDERS.items()
        }

    async def upload(self, file, filename, mime_type, category):
        self.upload_count += 1
        ref = self.ref(f"upload-{self.upload_count}")
        self.data[ref] = file.read()
        return {"storage_ref": ref, "drive_path": f"/AcervoLegal/{CATEGORY_FOLDERS[category]}/{filename}"}

    async def get_metadata(self, storage_ref):
        return {"id": storage_ref}

    async def list_files(self, folder_id):
        return self.children.get(folder_id, [])

    async def download_stream(self, storage_ref):
        self.downloads.append(storage_ref)
        if storage_ref not in self.data:
            raise StorageNotFound("Arquivo não encontrado.")
        data = self.data[storage_ref]
        for start in range(0, len(data), 3):
            yield data[start:start + 3]

    async def delete(self, storage_ref):
        del self.data[storage_ref]


def test_catalog_upload_download_and_recursive_sync(test_db_url):
    drive = FakeDrive()
    app = create_app(Settings(_env_file=None, database_url=test_db_url))
    app.dependency_overrides[get_drive] = lambda: drive
    dsn = make_url(test_db_url).set(drivername="postgresql").render_as_string(hide_password=False)
    content = f"PDF de teste {drive.scope}".encode()
    nested_content = f"Artigo de teste {drive.scope}".encode()

    async def verify_catalog():
        connection = await asyncpg.connect(dsn)
        try:
            item = await connection.fetchrow(
                """
                SELECT title, category, format, drive_path, file_size_bytes, sha256,
                       search_vector @@ plainto_tsquery('simple', 'Artigo') AS searchable
                FROM items WHERE storage_ref = $1
                """,
                drive.ref("article"),
            )
            assert dict(item) == {
                "title": "Artigo",
                "category": "artigo",
                "format": "md",
                "drive_path": "/AcervoLegal/artigos/subpasta/Artigo.md",
                "file_size_bytes": len(nested_content),
                "sha256": sha256(nested_content).hexdigest(),
                "searchable": True,
            }
        finally:
            await connection.close()

    async def clean_up():
        connection = await asyncpg.connect(dsn)
        try:
            await connection.execute("DELETE FROM items WHERE storage_ref LIKE $1", f"{drive.scope}-%")
        finally:
            await connection.close()

    try:
        with TestClient(app) as client:
            form = {"title": "Ficção de teste", "category": "ficcao", "tags": ["um", "dois"]}
            files = {"file": ("Ficção.pdf", content, "application/pdf")}
            result = client.post("/items/upload", data=form, files=files)
            assert result.status_code == 201, result.text
            item = result.json()
            assert item["sha256"] == sha256(content).hexdigest()
            assert item["file_size_bytes"] == len(content)
            assert item["tags"] == ["um", "dois"]
            assert client.post("/items/upload", data=form, files=files).status_code == 409
            assert drive.upload_count == 1

            response = client.get(f"/items/{item['id']}/file")
            assert response.status_code == 200
            assert response.content == content
            assert response.headers["content-type"] == "application/pdf"
            assert response.headers["content-disposition"] == "attachment; filename*=UTF-8''Fic%C3%A7%C3%A3o.pdf"
            assert client.get(f"/items/{uuid4()}/file").status_code == 404

            drive.children[drive.ref("ficcao")] = [
                {"id": item["storage_ref"], "name": "Ficção.pdf", "mimeType": "application/pdf"},
            ]
            drive.children[drive.ref("artigos")] = [
                {"id": drive.ref("nested"), "name": "subpasta", "mimeType": FOLDER_MIME},
            ]
            drive.children[drive.ref("nested")] = [
                {"id": drive.ref("article"), "name": "Artigo.md", "mimeType": "text/markdown"},
                {"id": drive.ref("copy"), "name": "Cópia.pdf", "mimeType": "application/pdf"},
                {"id": drive.ref("bad-format"), "name": "Não importar.exe", "mimeType": "application/octet-stream"},
                {"id": drive.ref("gone"), "name": "Sumiu.txt", "mimeType": "text/plain"},
            ]
            drive.data[drive.ref("article")] = nested_content
            drive.data[drive.ref("copy")] = content
            drive.downloads.clear()
            response = client.post("/sync/drive")
            assert response.status_code == 200, response.text
            outcome = response.json()
            assert outcome["checked"] == 5
            assert outcome["added"] == 1
            assert outcome["skipped_duplicate"] == 2
            assert {error["storage_ref"] for error in outcome["errors"]} == {drive.ref("gone"), drive.ref("bad-format")}
            assert item["storage_ref"] not in drive.downloads
            del drive.data[item["storage_ref"]]
            assert client.get(f"/items/{item['id']}/file").status_code == 404
            assert client.post("/sync/drive").json()["added"] == 0
        asyncio.run(verify_catalog())
    finally:
        asyncio.run(clean_up())
