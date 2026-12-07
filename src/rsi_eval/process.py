"""The ``process_summary`` command: evaluate the files in ``User_input``.

PDFs are converted to JSON first (see ``pdf_to_json``), into ``User_input/json/``,
and the evaluation runs on that copy, so it compares clean text rather than PDF
pages. Other files are copied there as they are. Typing ``process_summary`` is
then the same as running, from the repo folder::

    rsi-eval --source User_input/json/Source --summaries User_input/json/summaries

``rsi-eval`` reads ``.env`` itself. It works from any folder, and extra options
pass through (e.g. ``process_summary --refine``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # the repo folder (the package is installed editable)
INPUT = Path("User_input")
CONVERTED = INPUT / "json"  # git-ignored like the rest of User_input


def convert_inputs() -> tuple[Path, Path]:
    """User_input/Source and User_input/summaries as JSON under User_input/json/. Returns the two folders."""
    from .pdf_to_json import convert_folder

    folders = []
    for name in ("Source", "summaries"):
        src, out = INPUT / name, CONVERTED / name
        src.mkdir(parents=True, exist_ok=True)
        pairs = convert_folder(src, out)
        pdfs = sum(p.suffix.lower() == ".pdf" for p, _ in pairs)
        if pdfs:
            print(f"Converted {pdfs} PDF(s) in {src.as_posix()} to JSON in {out.as_posix()}")
        folders.append(out)
    return folders[0], folders[1]


def main() -> None:
    from .cli import main as run

    os.chdir(ROOT)  # .env, tools/, skills/, rubric/, output/ and .rsi_state/ are relative to the repo
    source, summaries = convert_inputs()
    run(["--source", source.as_posix(), "--summaries", summaries.as_posix(), *sys.argv[1:]])
