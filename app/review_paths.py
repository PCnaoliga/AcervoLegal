from pathlib import PurePosixPath


def review_path_parts(value: str) -> tuple[str, ...]:
    """Valida o caminho relativo e canônico usado pelo catálogo."""
    value.encode("utf-8")
    path = PurePosixPath(value)
    if (
        path.is_absolute() or path.suffix != ".md" or path.as_posix() != value
        or any(part.startswith(".") for part in path.parts)
        or any(char in value for char in ("\x00", "\\"))
        or ":" in path.parts[0]
    ):
        raise ValueError("Caminho de resenha inválido.")
    return path.parts
