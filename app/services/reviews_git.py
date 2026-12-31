import logging
import os
import re
import stat
import subprocess
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from uuid import UUID

import yaml

from app.catalog import CATEGORY_FOLDERS
from app.models import Item
from app.services.catalog_files import GDRIVE

logger = logging.getLogger(__name__)
_OPENING = re.compile(r"\A---[ \t]*\r?\n")
_CLOSING = re.compile(r"^(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", re.MULTILINE)
_SLUG_SEPARATOR = re.compile(r"[^a-z0-9]+")


class ReviewError(RuntimeError):
    pass


@dataclass(frozen=True)
class ReviewDocument:
    header: str
    metadata: dict
    body: str

    @property
    def text(self) -> str:
        return self.header + self.body

    @property
    def item_id(self) -> UUID | None:
        value = self.metadata.get("acervo_id")
        if value is None:
            return None
        try:
            return UUID(str(value))
        except ValueError as error:
            raise ReviewError("acervo_id não é um UUID válido.") from error

    def with_body(self, body: str) -> "ReviewDocument":
        header = self.header
        if body and not header.endswith("\n"):
            header += "\n"
        return ReviewDocument(header, self.metadata, body)


@dataclass(frozen=True)
class SavedReview:
    path: str
    document: ReviewDocument
    changed: bool


def slugify(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title.casefold()).encode("ascii", "ignore").decode("ascii")
    return _SLUG_SEPARATOR.sub("-", plain).strip("-")[:80].rstrip("-") or "item"


def parse_review(text: str) -> ReviewDocument | None:
    opening = _OPENING.match(text)
    if opening is None:
        return None
    closing = _CLOSING.search(text, pos=opening.end())
    if closing is None:
        raise ReviewError("Frontmatter YAML sem delimitador de fechamento.")
    try:
        metadata = yaml.safe_load(text[opening.end():closing.start()])
    except yaml.YAMLError as error:
        raise ReviewError("Frontmatter YAML inválido.") from error
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict) or not all(isinstance(key, str) for key in metadata):
        raise ReviewError("O frontmatter YAML precisa ser um mapa de propriedades.")
    body = text[closing.end():]
    if "\x00" in body:
        raise ReviewError("O corpo da resenha contém um caractere nulo.")
    return ReviewDocument(text[:closing.end()], metadata, body)


def _render(metadata: dict, body: str) -> ReviewDocument:
    frontmatter = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False)
    return ReviewDocument(f"---\n{frontmatter}---\n", metadata, body)


def _item_metadata(item: Item) -> dict:
    return {
        "acervo_id": str(item.id),
        "title": item.title,
        "author": item.author,
        "category": item.category.value,
        "status": item.status.value,
        "progress_page": item.progress_page,
        "progress_percent": float(item.progress_percent),
        "rating": float(item.rating) if item.rating is not None else None,
        "tags": item.tags,
        "gdrive_file_id": item.storage_ref if item.storage_driver == GDRIVE else None,
        "updated_at": item.updated_at.isoformat(),
    }


class ReviewsGit:
    def __init__(self, root: Path, auto_commit: bool):
        self.root = root.resolve()
        self.auto_commit = auto_commit

    def _path(self, relative_path: str) -> Path:
        relative = PurePosixPath(relative_path)
        if relative.is_absolute() or relative.suffix != ".md" or any(p.startswith(".") for p in relative.parts):
            raise ReviewError("Caminho de resenha inválido.")
        candidate = self.root.joinpath(*relative.parts)
        if candidate.resolve() != candidate:
            raise ReviewError("Links simbólicos não são aceitos para resenhas.")
        return candidate

    def paths(self) -> list[str]:
        def on_error(error: OSError) -> None:
            raise ReviewError("Não foi possível listar o diretório de resenhas.") from error

        if not self.root.exists():
            return []
        paths = []
        for directory, dirs, files in os.walk(self.root, onerror=on_error):
            current = Path(directory)
            dirs[:] = [name for name in dirs if not name.startswith(".") and not (current / name).is_symlink()]
            paths.extend(
                (current / name).relative_to(self.root).as_posix()
                for name in files
                if name.endswith(".md") and not name.startswith(".") and not (current / name).is_symlink()
            )
        return sorted(paths)

    def read(self, relative_path: str) -> ReviewDocument | None:
        try:
            text = self._path(relative_path).read_bytes().decode("utf-8")
        except (OSError, UnicodeError) as error:
            raise ReviewError("Não foi possível ler a resenha em UTF-8.") from error
        return parse_review(text)

    def _read_linked(self, relative_path: str, item_id: UUID) -> ReviewDocument:
        document = self.read(relative_path)
        if document is None or document.item_id != item_id:
            raise ReviewError("O acervo_id da resenha não corresponde ao item.")
        return document

    def _write(self, relative_path: str, document: ReviewDocument, *, create_only: bool = False) -> None:
        path = self._path(relative_path)
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, prefix=".resenha-", delete=False) as file:
                temporary = Path(file.name)
                if path.exists():
                    os.fchmod(file.fileno(), stat.S_IMODE(path.stat().st_mode))
                file.write(document.text.encode("utf-8"))
            if create_only:
                # Publica o arquivo completo sem sobrescrever um caminho já existente.
                os.link(temporary, path)
            else:
                temporary.replace(path)
        except (OSError, UnicodeError) as error:
            raise ReviewError("Não foi possível gravar a resenha.") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def initialize(self, item: Item) -> SavedReview:
        if item.review_md_path:
            path = item.review_md_path
            return SavedReview(path, self._read_linked(path, item.id), False)
        folder = CATEGORY_FOLDERS[item.category]
        path = f"{folder}/{slugify(item.title)}-{item.id}.md"
        if self._path(path).exists():
            return SavedReview(path, self._read_linked(path, item.id), False)
        title = " ".join(item.title.splitlines())
        document = _render(_item_metadata(item), f"\n# {title}\n\n## Resenha\n\n## Citações Favoritas\n")
        self._write(path, document, create_only=True)
        return SavedReview(path, document, True)

    def update_body(self, item: Item, body: str) -> SavedReview:
        path = item.review_md_path
        if path is None:
            raise ReviewError("Crie a resenha do item antes de atualizá-la.")
        current = self._read_linked(path, item.id)
        if current.body == body:
            return SavedReview(path, current, False)
        document = current.with_body(body)
        self._write(path, document)
        return SavedReview(path, document, True)

    def sync_item_frontmatter(self, item: Item, fields: set[str]) -> SavedReview:
        path = item.review_md_path
        if path is None:
            raise ReviewError("Item sem resenha vinculada.")
        current = self._read_linked(path, item.id)
        values = _item_metadata(item)
        # Não sobrescreve outros campos que tenham sido editados localmente.
        metadata = {**current.metadata, **{key: values[key] for key in fields | {"updated_at"}}}
        document = _render(metadata, current.body)
        if document.text == current.text:
            return SavedReview(path, current, False)
        self._write(path, document)
        return SavedReview(path, document, True)

    def commit(self, review: SavedReview) -> str | None:
        if not self.auto_commit or not review.changed:
            return None
        command = ["git", "-C", str(self.root), "--literal-pathspecs"]
        options = {"timeout": 20, "capture_output": True, "check": True}
        try:
            subprocess.run([*command, "add", "--", review.path], **options)
            subprocess.run([
                *command, "commit", "--only", "-m", f"resenha: atualiza {review.path}", "--", review.path,
            ], **options)
        except (subprocess.SubprocessError, OSError):
            logger.warning("Não foi possível criar o commit da resenha: %s", review.path)
            return "A resenha foi gravada, mas o Git não criou o commit automático."
        return None
