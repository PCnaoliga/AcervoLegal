import os
from collections.abc import AsyncGenerator, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from functools import partial
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import BinaryIO

import httplib2
from anyio import CancelScope, to_thread
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.discovery import Resource, build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload
from requests import Session

from app.catalog import CATEGORY_FOLDERS, Category
from app.config import Settings
from app.services.storage.base import StorageDriver, StorageError, StorageNotFound, UploadedFile

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
FOLDER_MIME = "application/vnd.google-apps.folder"
FILE_FIELDS = "id,name,mimeType,size,trashed"
CHUNK_SIZE = 4 * 1024 * 1024
RETRIES = 3
HEALTH_TIMEOUT = 5


@dataclass(frozen=True)
class CategoryFolder:
    id: str
    path: str


def save_token(path: Path, credentials: Credentials) -> None:
    """Grava o token com permissões restritas e sem deixar JSON parcial."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".token-", delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(credentials.to_json().encode("utf-8"))
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def drive_client(credentials: Credentials, *, timeout: int = 30) -> Resource:
    http = AuthorizedHttp(credentials, http=httplib2.Http(timeout=timeout))
    try:
        return build("drive", "v3", http=http, cache_discovery=False)
    except BaseException:
        http.close()
        raise


@contextmanager
def drive_errors() -> Iterator[None]:
    """Traduz erros sem expor respostas ou detalhes da autenticação."""
    try:
        yield
    except HttpError as error:
        if error.resp.status == 404:
            raise StorageNotFound("Arquivo ou pasta não encontrado no Google Drive.") from error
        raise StorageError(f"Google Drive retornou HTTP {error.resp.status}.") from error
    except (GoogleAuthError, httplib2.HttpLib2Error, OSError, ValueError) as error:
        raise StorageError("Não foi possível acessar o Google Drive. Confira a conexão e o token OAuth.") from error


def _escape_query(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _list(service: Resource, query: str, *, retries: int = RETRIES) -> list[dict]:
    results = []
    page_token = None
    while True:
        page = service.files().list(
            q=f"trashed = false and ({query})",
            fields=f"nextPageToken,files({FILE_FIELDS})",
            pageToken=page_token,
            pageSize=1000,
            spaces="drive",
            includeItemsFromAllDrives=True,
            supportsAllDrives=True,
        ).execute(num_retries=retries)
        results.extend(page.get("files", []))
        page_token = page.get("nextPageToken")
        if not page_token:
            return results


def _children_query(folder_id: str) -> str:
    return f"'{_escape_query(folder_id)}' in parents"


def root_folder(service: Resource, settings: Settings, *, retries: int = RETRIES) -> dict:
    if settings.gdrive_root_folder_id:
        folder = service.files().get(
            fileId=settings.gdrive_root_folder_id, fields=FILE_FIELDS, supportsAllDrives=True,
        ).execute(num_retries=retries)
        if folder["mimeType"] != FOLDER_MIME or folder.get("trashed"):
            raise StorageError("GDRIVE_ROOT_FOLDER_ID não aponta para uma pasta ativa.")
        return folder
    matches = _list(
        service,
        f"{_children_query('root')} and mimeType = '{FOLDER_MIME}' "
        f"and name = '{_escape_query(settings.gdrive_root_folder_name)}'",
        retries=retries,
    )
    if len(matches) != 1:
        raise StorageError("Não foi possível identificar uma única pasta raiz. Defina GDRIVE_ROOT_FOLDER_ID.")
    return matches[0]


def existing_category_folders(service: Resource, root_id: str) -> dict[str, str]:
    expected = set(CATEGORY_FOLDERS.values())
    folders = {}
    for folder in _list(service, f"{_children_query(root_id)} and mimeType = '{FOLDER_MIME}'"):
        name = folder["name"]
        if name not in expected:
            continue
        if name in folders:
            raise StorageError(f"Há duas subpastas com o nome {name!r} na raiz do acervo.")
        folders[name] = folder["id"]
    return folders


class GoogleDriveDriver(StorageDriver):
    def __init__(self, settings: Settings):
        self._settings = settings
        self._token_lock = Lock()
        self._folders_lock = Lock()
        self._folders: dict[Category, CategoryFolder] | None = None

    @contextmanager
    def _client(self, *, timeout: int = 30) -> Iterator[Resource]:
        with drive_errors():
            with self._token_lock:
                path = self._settings.gdrive_token_path
                if not path.is_file():
                    raise StorageError("Token OAuth do Google Drive ausente. Execute scripts/auth_gdrive.py.")
                try:
                    credentials = Credentials.from_authorized_user_file(path, DRIVE_SCOPES)
                except (AttributeError, TypeError, ValueError) as error:
                    raise StorageError("Token OAuth do Google Drive malformado. Autorize o aplicativo novamente.") from error
                if not credentials.valid and credentials.refresh_token:
                    with Session() as session:
                        credentials.refresh(partial(Request(session=session), timeout=timeout))
                    save_token(path, credentials)
                if not credentials.valid:
                    raise StorageError("Token OAuth do Google Drive inválido. Autorize o aplicativo novamente.")
            with drive_client(credentials, timeout=timeout) as service:
                yield service

    async def check_access(self) -> None:
        def probe() -> None:
            with self._client(timeout=HEALTH_TIMEOUT) as service:
                root_folder(service, self._settings, retries=0)

        await to_thread.run_sync(probe)

    def _category_folders(self) -> dict[Category, CategoryFolder]:
        with self._folders_lock:
            if self._folders is None:
                with self._client() as service:
                    root = root_folder(service, self._settings)
                    existing = existing_category_folders(service, root["id"])
                    folders = {}
                    for category, name in CATEGORY_FOLDERS.items():
                        folder_id = existing.get(name)
                        if folder_id is None:
                            folder_id = service.files().create(
                                body={"name": name, "mimeType": FOLDER_MIME, "parents": [root["id"]]},
                                fields="id",
                                supportsAllDrives=True,
                            ).execute()["id"]
                        folders[category] = CategoryFolder(folder_id, f"/{root['name']}/{name}")
                    self._folders = folders
            return self._folders.copy()

    async def category_folders(self) -> dict[Category, CategoryFolder]:
        return await to_thread.run_sync(self._category_folders)

    async def upload(
        self, file_bytes: bytes | BinaryIO, filename: str, mime_type: str, category: Category
    ) -> UploadedFile:
        def send() -> UploadedFile:
            folder = self._category_folders()[category]
            with ExitStack() as resources:
                service = resources.enter_context(self._client())
                source = resources.enter_context(BytesIO(file_bytes)) if isinstance(file_bytes, bytes) else file_bytes
                source.seek(0, os.SEEK_END)
                empty = source.tell() == 0
                source.seek(0)
                media = MediaIoBaseUpload(source, mimetype=mime_type, chunksize=CHUNK_SIZE, resumable=not empty)
                request = service.files().create(
                    body={"name": filename, "parents": [folder.id], "mimeType": mime_type},
                    media_body=media,
                    fields="id",
                    supportsAllDrives=True,
                )
                if empty:
                    # A API retomável exige ao menos um byte; o multipart vazio é pequeno.
                    result = request.execute()
                else:
                    result = None
                    while result is None:
                        _, result = request.next_chunk(num_retries=RETRIES)
                return {"storage_ref": result["id"], "drive_path": f"{folder.path}/{filename}"}

        return await to_thread.run_sync(send)

    async def list_files(self, folder_id: str) -> list[dict]:
        def fetch() -> list[dict]:
            with self._client() as service:
                return _list(service, _children_query(folder_id))

        return await to_thread.run_sync(fetch)

    async def download_stream(self, storage_ref: str) -> AsyncGenerator[bytes, None]:
        resources = ExitStack()
        try:
            def start() -> tuple[MediaIoBaseDownload, BytesIO]:
                service = resources.enter_context(self._client())
                buffer = resources.enter_context(BytesIO())
                request = service.files().get_media(fileId=storage_ref, supportsAllDrives=True)
                return MediaIoBaseDownload(buffer, request, chunksize=CHUNK_SIZE), buffer

            downloader, buffer = await to_thread.run_sync(start)

            def next_chunk() -> tuple[bytes, bool]:
                with drive_errors():
                    _, done = downloader.next_chunk(num_retries=RETRIES)
                    data = buffer.getvalue()
                    buffer.seek(0)
                    buffer.truncate()
                    return data, done

            done = False
            while not done:
                data, done = await to_thread.run_sync(next_chunk)
                if data:
                    yield data
        finally:
            with CancelScope(shield=True):
                await to_thread.run_sync(resources.close)

    async def get_metadata(self, storage_ref: str) -> dict:
        def fetch() -> dict:
            with self._client() as service:
                return service.files().get(
                    fileId=storage_ref, fields=FILE_FIELDS, supportsAllDrives=True,
                ).execute(num_retries=RETRIES)

        return await to_thread.run_sync(fetch)

    async def delete(self, storage_ref: str) -> None:
        def remove() -> None:
            with self._client() as service:
                service.files().delete(fileId=storage_ref, supportsAllDrives=True).execute(num_retries=RETRIES)

        await to_thread.run_sync(remove)
