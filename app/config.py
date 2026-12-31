from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+asyncpg://acervolegal:acervolegal@127.0.0.1:5433/acervolegal"
    gdrive_credentials_path: Path = Path("credentials/client_secret.json")
    gdrive_token_path: Path = Path("credentials/token.json")
    gdrive_root_folder_name: str = "AcervoLegal"
    gdrive_root_folder_id: str | None = None
    reviews_repo_path: Path = Path("./resenhas")
    reviews_auto_commit: bool = False
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    @field_validator("gdrive_root_folder_id", mode="before")
    @classmethod
    def empty_folder_id(cls, value: str | None) -> str | None:
        return (value.strip() or None) if isinstance(value, str) else value


@lru_cache
def get_settings() -> Settings:
    return Settings()
