import logging
import os
import re
import stat
import subprocess
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import yaml

from app.catalog import CATEGORY_FOLDERS, Category
from app.models import Item
from app.review_paths import review_path_parts
from app.services.catalog_files import GDRIVE

logger = logging.getLogger(__name__)
_OPENING = re.compile(r"\A---[ \t]*\r?\n")
_CLOSING = re.compile(r"^(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", re.MULTILINE)
_SLUG_SEPARATOR = re.compile(r"[^a-z0-9]+")
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_TEMPLATE_ROOT = Path(__file__).resolve().parents[1] / "templates_md"
_TEMPLATE_DIRECTORIES = {"_templates", "templates_md"}
_REVIEW_TEMPLATES = {
    Category.ficcao: "Template-Resenha.md",
    Category.nao_ficcao: "Template-Resenha.md",
    Category.diversao: "Template-Resenha.md",
    Category.tecnico: "Template-tecnico.md",
    Category.artigo: "Template-tecnico.md",
    Category.referencia: "Template-tecnico.md",
}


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
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError) as error:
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


def _new_review(item: Item) -> ReviewDocument:
    template_path = _TEMPLATE_ROOT / _REVIEW_TEMPLATES[item.category]
    try:
        template = parse_review(template_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ReviewError) as error:
        raise ReviewError("Não foi possível carregar o modelo Markdown da categoria.") from error
    if template is None:
        raise ReviewError("O modelo Markdown da categoria não tem frontmatter.")
    title = " ".join(item.title.splitlines())
    return _render(
        {**template.metadata, **_item_metadata(item)},
        template.body.replace("{{title}}", title),
    )


class ReviewsGit:
    def __init__(self, root: Path, auto_commit: bool):
        self.root = root.resolve()
        self.auto_commit = auto_commit

    @contextmanager
    def _directory(self, parts: tuple[str, ...] = (), *, create: bool = False) -> Iterator[int]:
        # Cada operação usa o diretório aberto, sem reavaliar caminhos ou seguir symlinks.
        fd = os.open(self.root.anchor, _DIRECTORY_FLAGS)
        try:
            for part in (*self.root.parts[1:], *parts):
                if create:
                    try:
                        os.mkdir(part, dir_fd=fd)
                    except FileExistsError:
                        pass
                child = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def _note(self, relative_path: str, *, create: bool = False) -> Iterator[tuple[int, str]]:
        try:
            *parents, name = review_path_parts(relative_path)
        except ValueError as error:
            raise ReviewError("Caminho de resenha inválido.") from error
        with self._directory(tuple(parents), create=create) as fd:
            yield fd, name

    @staticmethod
    def _require_regular(info: os.stat_result) -> None:
        if not stat.S_ISREG(info.st_mode):
            raise ReviewError("A resenha precisa ser um arquivo regular, sem links simbólicos.")

    def _exists(self, relative_path: str) -> bool:
        try:
            with self._note(relative_path) as (fd, name):
                self._require_regular(os.stat(name, dir_fd=fd, follow_symlinks=False))
                return True
        except FileNotFoundError:
            return False
        except OSError as error:
            raise ReviewError("Não foi possível verificar o caminho da resenha.") from error

    def paths(self) -> list[str]:
        def on_error(error: OSError) -> None:
            if not isinstance(error, FileNotFoundError):
                raise error

        paths = []
        try:
            with self._directory() as root_fd:
                for directory, dirs, files, fd in os.fwalk(
                    ".", follow_symlinks=False, onerror=on_error, dir_fd=root_fd,
                ):
                    dirs[:] = [
                        name for name in dirs if not name.startswith(".") and name not in _TEMPLATE_DIRECTORIES
                    ]
                    for name in files:
                        relative = (Path(directory) / name).as_posix()
                        try:
                            review_path_parts(relative)
                            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                        except (ValueError, FileNotFoundError):
                            continue
                        if not stat.S_ISLNK(info.st_mode):
                            paths.append(relative)
        except FileNotFoundError:
            return []
        except OSError as error:
            raise ReviewError("Não foi possível listar o diretório de resenhas.") from error
        return sorted(paths)

    def read(self, relative_path: str) -> ReviewDocument | None:
        try:
            with self._note(relative_path) as (fd, name):
                handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                try:
                    self._require_regular(os.fstat(handle))
                    with os.fdopen(handle, "rb", closefd=False) as file:
                        text = file.read().decode("utf-8")
                finally:
                    os.close(handle)
        except (OSError, UnicodeError) as error:
            raise ReviewError("Não foi possível ler a resenha em UTF-8.") from error
        return parse_review(text)

    def _read_linked(self, relative_path: str, item_id: UUID) -> ReviewDocument:
        document = self.read(relative_path)
        if document is None or document.item_id != item_id:
            raise ReviewError("O acervo_id da resenha não corresponde ao item.")
        return document

    def _write(self, relative_path: str, document: ReviewDocument, *, create_only: bool = False) -> None:
        try:
            data = document.text.encode("utf-8")
            with self._note(relative_path, create=create_only) as (fd, name):
                temporary = f".resenha-{uuid4().hex}"
                handle = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd)
                try:
                    with os.fdopen(handle, "wb") as file:
                        if not create_only:
                            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                            self._require_regular(info)
                            os.fchmod(file.fileno(), info.st_mode & 0o777)
                        file.write(data)
                    if create_only:
                        os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                    else:
                        os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
                finally:
                    try:
                        os.unlink(temporary, dir_fd=fd)
                    except FileNotFoundError:
                        pass
        except (OSError, UnicodeError) as error:
            raise ReviewError("Não foi possível gravar a resenha.") from error

    def initialize(self, item: Item) -> SavedReview:
        if item.review_md_path:
            path = item.review_md_path
            return SavedReview(path, self._read_linked(path, item.id), False)
        folder = CATEGORY_FOLDERS[item.category]
        path = f"{folder}/{slugify(item.title)}-{item.id}.md"
        if self._exists(path):
            return SavedReview(path, self._read_linked(path, item.id), False)
        document = _new_review(item)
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
