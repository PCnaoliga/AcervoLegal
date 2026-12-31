import asyncio
import os
import subprocess
import sys
from uuid import UUID

import asyncpg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from app.config import Settings
from app.main import create_app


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
