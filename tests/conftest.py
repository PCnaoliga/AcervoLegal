import os
import subprocess
import sys

import pytest
from sqlalchemy.engine import make_url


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
