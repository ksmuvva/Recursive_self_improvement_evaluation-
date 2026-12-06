from pathlib import Path

import pytest

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sample"


@pytest.fixture
def sample_dirs() -> tuple[Path, Path]:
    return SAMPLE / "sources", SAMPLE / "summaries"
