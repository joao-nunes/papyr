"""The one place evaluation reads PDFs, behind a typed interface.

Some PyMuPDF functions are untyped, so mypy allows untyped calls in this module only
(pyproject.toml, [[tool.mypy.overrides]]).
"""

import hashlib
from pathlib import Path

import pymupdf


def page_texts(path: Path) -> list[str]:
    """The text PyMuPDF extracts from each page, in physical page order."""
    with pymupdf.open(str(path)) as document:
        return [str(page.get_text()) for page in document]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def pdfs_by_sha256(folder: Path) -> dict[str, Path]:
    return {
        sha256(path): path
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path.suffix.lower() == ".pdf"
    }
