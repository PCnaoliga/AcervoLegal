from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from typing import BinaryIO, TypedDict

from app.catalog import Category


class UploadedFile(TypedDict):
    storage_ref: str
    drive_path: str


class StorageError(RuntimeError):
    pass


class StorageNotFound(StorageError):
    pass


class StorageDriver(ABC):
    @abstractmethod
    async def upload(
        self, file_bytes: bytes | BinaryIO, filename: str, mime_type: str, category: Category
    ) -> UploadedFile: ...

    @abstractmethod
    async def list_files(self, folder_id: str) -> list[dict]: ...

    @abstractmethod
    def download_stream(self, storage_ref: str) -> AsyncGenerator[bytes, None]: ...

    @abstractmethod
    async def get_metadata(self, storage_ref: str) -> dict: ...

    @abstractmethod
    async def delete(self, storage_ref: str) -> None: ...
