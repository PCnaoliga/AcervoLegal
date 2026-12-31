import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_drive
from app.config import Settings
from app.database import get_session
from app.main import create_app


class AvailableDrive:
    async def check_access(self):
        pass


class UnavailablePostgres:
    def begin(self):
        raise ConnectionRefusedError("Detalhes da conexão não devem aparecer na API.")


def test_health_reports_all_checks_when_available(test_db_url, tmp_path):
    app = create_app(Settings(_env_file=None, database_url=test_db_url, reviews_repo_path=tmp_path))
    app.dependency_overrides[get_drive] = AvailableDrive
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"postgres": "ok", "reviews": "ok", "drive_oauth": "ok"},
    }


@pytest.mark.parametrize("token_content", [None, "[]"])
def test_health_reports_individual_failures_without_leaking_details(tmp_path, token_content):
    token_path = tmp_path / "token.json"
    if token_content is not None:
        token_path.write_text(token_content)
    app = create_app(Settings(
        _env_file=None, reviews_repo_path=tmp_path / "missing", gdrive_token_path=token_path,
    ))
    app.dependency_overrides[get_session] = UnavailablePostgres
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 503
        assert response.json() == {
            "status": "degraded",
            "checks": {"postgres": "unavailable", "reviews": "unavailable", "drive_oauth": "unavailable"},
        }
