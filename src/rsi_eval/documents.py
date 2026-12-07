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
    # A structured record: render it as labelled text, keeping the structure.
    return "\n".join(_render(data)).strip()


# A text field is used on its own only when it carries most of the file's text;
# otherwise a short field such as {"source": "someService"} would hide the document.
TEXT_FIELD_SHARE = 0.5


def _find_text_field(data: object) -> str | None:
    if isinstance(data, dict):
        total = sum(len(s) for s in _iter_strings(data))
        for key in JSON_TEXT_KEYS:
            value = data.get(key)
            if isinstance(value, str) and value.strip() and len(value) >= TEXT_FIELD_SHARE * total:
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


def _label(key: str) -> str:
    """'basis_of_claim' -> 'Basis of claim'; 'fearOfHarm' -> 'Fear of harm'."""
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(key)).replace("_", " ").replace("-", " ").split()
    text = " ".join(words).lower()
    return text[:1].upper() + text[1:]


def _scalar(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    text = str(value).strip()
    return text or None


def _item_name(item: dict, index: int) -> str:
    for key in ("number", "id", "index", "no", "num"):
        if _scalar(item.get(key)) is not None:
            return str(item[key])
    return str(index)


def _render(data: object, heading: str = "", depth: int = 0):
    """Labelled lines in document order. Empty values are left out.

    Each list item of objects becomes its own block named by its number, e.g.
    'Interview questions 36' with 'Question: ...' and 'Answer: ...' lines, so a
    reference such as "[Question 36]" can be found in the text.
    """
    if isinstance(data, dict):
        scalars, nested = [], []
        for key, value in data.items():
            (nested if isinstance(value, (dict, list)) else scalars).append((key, value))
        lines = []
        for key, value in scalars:
            text = _scalar(value)
            if text is not None and not (heading and key in ("number", "id", "index", "no", "num")
                                         and heading.endswith(f" {text}")):
                lines.append(f"{_label(key)}: {text}")
        if heading and lines or heading and nested:
            yield ""
            yield "#" * min(depth, 6) + " " + heading
        yield from lines
        for key, value in nested:
            yield from _render(value, _label(key), depth + 1)
    elif isinstance(data, list):
        if all(not isinstance(v, (dict, list)) for v in data):
            values = [t for t in (_scalar(v) for v in data) if t is not None]
            if values:
                yield f"{heading}: " + "; ".join(values) if heading else "; ".join(values)
            return
        for i, item in enumerate(data, 1):
            name = f"{heading} {_item_name(item, i)}" if isinstance(item, dict) else f"{heading} {i}"
            yield from _render(item, name.strip(), depth)
    else:
        text = _scalar(data)
        if text is not None:
            yield f"{heading}: {text}" if heading else text


@extractor("html", "htm")
def _html(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h[1-6]>|</li>", "\n", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())


@extractor("pdf")
def _pdf(path: Path) -> str:
    # Pages joined up: headers/footers out, a sentence broken by a page break rejoined.
    from .pdf_to_json import pdf_text

    return pdf_text(path)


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
