"""Turn any supported input file into plain text.

The agent works on text, whatever the original format. Each format is one small
extractor function registered by file extension, so adding a format is one
function plus one ``@extractor(...)`` line.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable
from pathlib import Path

Extractor = Callable[[Path], str]

_EXTRACTORS: dict[str, Extractor] = {}

# Keys we look for first when a JSON file holds a document as a field.
JSON_TEXT_KEYS = ("text", "content", "body", "summary", "source", "document")


class UnsupportedFormatError(ValueError):
    """Raised when no extractor is registered for a file's extension."""


def extractor(*extensions: str) -> Callable[[Extractor], Extractor]:
    """Register a function as the text extractor for the given extensions."""

    def register(func: Extractor) -> Extractor:
        for ext in extensions:
            _EXTRACTORS[ext.lower().lstrip(".")] = func
        return func

    return register


def supported_extensions() -> list[str]:
    return sorted(_EXTRACTORS)


def is_supported(path: Path) -> bool:
    return path.suffix.lower().lstrip(".") in _EXTRACTORS


def extract_text(path: Path) -> str:
    """Return the plain text of ``path`` using the extractor for its extension."""
    ext = path.suffix.lower().lstrip(".")
    func = _EXTRACTORS.get(ext)
    if func is None:
        raise UnsupportedFormatError(
            f"No extractor for '.{ext}' ({path.name}). Supported: {', '.join(supported_extensions())}"
        )
    return func(path).strip()


@extractor("txt", "md", "markdown", "text", "rst")
def _plain(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


@extractor("json")
def _json(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    found = _find_text_field(data)
    if found is not None:
        return found
    # No obvious text field: flatten every string value in document order.
    return "\n".join(_iter_strings(data))


def _find_text_field(data: object) -> str | None:
    if isinstance(data, dict):
        for key in JSON_TEXT_KEYS:
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return None


def _iter_strings(data: object):
    if isinstance(data, str):
        if data.strip():
            yield data
    elif isinstance(data, dict):
        for value in data.values():
            yield from _iter_strings(value)
    elif isinstance(data, list):
        for value in data:
            yield from _iter_strings(value)


@extractor("html", "htm")
def _html(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h[1-6]>|</li>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())


@extractor("pdf")
def _pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n\n".join((page.extract_text() or "") for page in reader.pages)


@extractor("docx")
def _docx(path: Path) -> str:
    import docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)
