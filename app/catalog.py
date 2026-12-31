from enum import StrEnum
from pathlib import PurePosixPath


class Category(StrEnum):
    tecnico = "tecnico"
    ficcao = "ficcao"
    nao_ficcao = "nao_ficcao"
    artigo = "artigo"
    referencia = "referencia"
    diversao = "diversao"


CATEGORY_FOLDERS = {
    Category.tecnico: "tecnico",
    Category.ficcao: "ficcao",
    Category.nao_ficcao: "nao_ficcao",
    Category.artigo: "artigos",
    Category.referencia: "referencias",
    Category.diversao: "diversao",
}


class Status(StrEnum):
    quero_ler = "quero_ler"
    lendo = "lendo"
    lido = "lido"
    abandonado = "abandonado"


FORMATS = {
    ".pdf": "pdf",
    ".epub": "epub",
    ".mobi": "mobi",
    ".md": "md",
    ".txt": "txt",
    ".html": "web",
    ".htm": "web",
    ".url": "web",
}


def file_format(filename: str) -> str | None:
    return FORMATS.get(PurePosixPath(filename).suffix.lower())
