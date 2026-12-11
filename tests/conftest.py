from pathlib import Path

import pytest

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sample"


@pytest.fixture
def sample_dirs() -> tuple[Path, Path]:
    return SAMPLE / "sources", SAMPLE / "summaries"


def docx_text(path) -> str:
    """All the text of a Word report: paragraphs, then table cells."""
    from docx import Document
    doc = Document(str(path))
    cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
    return "\n".join([p.text for p in doc.paragraphs] + cells)
