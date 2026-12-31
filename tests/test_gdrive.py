import asyncio
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, Mock

import httplib2
from googleapiclient.http import HttpRequest

from app.catalog import CATEGORY_FOLDERS, Category
from app.config import Settings
from app.services.storage import gdrive


def test_category_cache_fetches_paginated_folders_and_creates_missing(monkeypatch):
    driver = gdrive.GoogleDriveDriver(Settings(_env_file=None, gdrive_root_folder_id="root-id"))
    service = MagicMock()
    files = service.files.return_value
    files.get.return_value.execute.return_value = {
        "name": "AcervoLegal", "id": "root-id", "mimeType": gdrive.FOLDER_MIME,
    }
    first, *others, last = CATEGORY_FOLDERS.values()
    files.list.return_value.execute.side_effect = [
        {"nextPageToken": "page-2", "files": [{"id": first, "name": first}]},
        {"files": [{"id": name, "name": name} for name in others]},
    ]
    files.create.return_value.execute.return_value = {"id": last}

    @contextmanager
    def client():
        yield service

    monkeypatch.setattr(driver, "_client", client)
    folders = asyncio.run(driver.category_folders())
    assert set(folders) == set(Category)
    assert folders[Category.artigo].path == "/AcervoLegal/artigos"
    assert folders[Category.diversao].id == last
    assert files.list.call_args_list[1].kwargs["pageToken"] == "page-2"
    assert files.create.call_count == 1
    assert asyncio.run(driver.category_folders()) == folders
    assert files.get.call_count == 1


def test_stream_uses_ranges_and_closes_on_early_exit(monkeypatch):
    driver = gdrive.GoogleDriveDriver(Settings(_env_file=None))
    service = MagicMock()
    http = Mock()
    http.request.side_effect = [
        (httplib2.Response({"status": "206", "content-range": "bytes 0-2/6"}), b"abc"),
        (httplib2.Response({"status": "206", "content-range": "bytes 3-5/6"}), b"def"),
    ]
    service.files.return_value.get_media.return_value = HttpRequest(
        http, Mock(), "https://example.invalid/drive/download"
    )
    closed = []

    @contextmanager
    def client():
        try:
            yield service
        finally:
            closed.append(True)

    monkeypatch.setattr(driver, "_client", client)
    monkeypatch.setattr(gdrive, "CHUNK_SIZE", 3)

    async def fetch():
        return [chunk async for chunk in driver.download_stream("drive-id")]

    assert asyncio.run(fetch()) == [b"abc", b"def"]
    assert [call.kwargs["headers"]["range"] for call in http.request.call_args_list] == [
        "bytes=0-2", "bytes=3-5",
    ]
    assert closed == [True]

    async def cancel():
        http.request.side_effect = [
            (httplib2.Response({"status": "206", "content-range": "bytes 0-2/6"}), b"abc"),
        ]
        stream = driver.download_stream("drive-id")
        assert await anext(stream) == b"abc"
        await stream.aclose()

    asyncio.run(cancel())
    assert closed == [True, True]


def test_upload_uses_resumable_media_with_the_original_file(monkeypatch, tmp_path):
    driver = gdrive.GoogleDriveDriver(Settings(_env_file=None))
    service = MagicMock()
    files = service.files.return_value
    files.create.return_value.next_chunk.side_effect = [
        (None, None), (None, {"id": "uploaded"}),
    ]

    @contextmanager
    def client():
        yield service

    monkeypatch.setattr(driver, "_client", client)
    monkeypatch.setattr(driver, "_category_folders", lambda: {
        Category.ficcao: gdrive.CategoryFolder("folder-id", "/AcervoLegal/ficcao")
    })
    path = tmp_path / "livro.pdf"
    path.write_bytes(b"example")
    with path.open("rb") as source:
        uploaded = asyncio.run(driver.upload(source, path.name, "application/pdf", Category.ficcao))
        media = files.create.call_args.kwargs["media_body"]
        assert media.resumable() and media.stream() is source
        assert files.create.return_value.next_chunk.call_count == 2
    assert uploaded == {"storage_ref": "uploaded", "drive_path": "/AcervoLegal/ficcao/livro.pdf"}


def test_expired_token_is_refreshed_and_rewritten_with_private_permissions(monkeypatch, tmp_path):
    token: Path = tmp_path / "token.json"
    token.write_text("{}")
    driver = gdrive.GoogleDriveDriver(Settings(_env_file=None, gdrive_token_path=token))
    creds = Mock(valid=False, refresh_token="test-refresh")
    creds.refresh.side_effect = lambda request: setattr(creds, "valid", True)
    creds.to_json.return_value = '{"token": "test-renewed"}'
    monkeypatch.setattr(gdrive.Credentials, "from_authorized_user_file", Mock(return_value=creds))
    monkeypatch.setattr(gdrive, "drive_client", Mock(return_value=MagicMock()))
    with driver._client():
        pass
    creds.refresh.assert_called_once()
    assert token.read_text() == '{"token": "test-renewed"}'
    assert token.stat().st_mode & 0o777 == 0o600
