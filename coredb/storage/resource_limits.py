"""Bounded persisted-input helpers shared by load and recovery paths."""

import os

from ..exceptions import DatabaseResourceLimitError


def validate_positive_limit(value: int, name: str) -> int:
    """Return one exact positive integer configuration limit."""
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def read_bounded_file(file_path: str, max_bytes: int) -> bytes:
    """Read no more than ``max_bytes`` and reject larger open files."""
    with open(file_path, "rb") as file:
        size = os.fstat(file.fileno()).st_size
        if size > max_bytes:
            raise DatabaseResourceLimitError(
                "file size", max_bytes, size, file_path
            )
        content = file.read(max_bytes + 1)

    if len(content) > max_bytes:
        raise DatabaseResourceLimitError(
            "file size", max_bytes, len(content), file_path
        )
    return content
