"""The ``process_summary`` command: evaluate the files in ``User_input``.

Typing ``process_summary`` is the same as running, from the repo folder::

    rsi-eval --source User_input/Source --summaries User_input/summaries

``rsi-eval`` reads ``.env`` itself. It works from any folder, and extra options
pass through (e.g. ``process_summary --refine``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # the repo folder (the package is installed editable)


def main() -> None:
    from .cli import main as run

    os.chdir(ROOT)  # .env, tools/, skills/, rubric/, output/ and .rsi_state/ are relative to the repo
    run(["--source", "User_input/Source", "--summaries", "User_input/summaries", *sys.argv[1:]])
