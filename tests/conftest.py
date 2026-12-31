import asyncio
import os
import subprocess
import sys
from uuid import UUID, uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from app.catalog import CATEGORY_FOLDERS
from app.config import Settings
from app.main import create_app
from app.services.storage.base import StorageNotFound
from app.services.storage.gdrive import CategoryFolder


@pytest.fixture(scope="session")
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


@pytest.fixture
def test_dsn(test_db_url):
    return make_url(test_db_url).set(drivername="postgresql").render_as_string(hide_password=False)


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


@pytest.fixture
def fake_drive():
    return FakeDrive()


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
