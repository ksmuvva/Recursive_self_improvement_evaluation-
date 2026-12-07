"""Read settings from a ``.env`` file, so keys and model names can live in one place.

Only ``KEY=value`` lines are read (``#`` comments, blank lines, ``export KEY=value``
and quoted values are fine). A variable that is already set in the shell wins over
the file, so ``$env:OPENAI_API_KEY = ...`` in PowerShell still works. No extra
package is needed.
"""

from __future__ import annotations

import os
from pathlib import Path

EMBEDDING_MODEL_ENV = "OPENAI_EMBEDDING_MODEL"
"""The embedding model for the semantic_judgment tool. Not set = the tool does not run."""


def load_env_file(path: Path = Path(".env")) -> list[str]:
    """Set the variables in ``path`` that are not set yet. Returns the names it set."""
    if not path.is_file():
        return []
    loaded = []
    for raw in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        line = line.removeprefix("export ")
        key, value = (part.strip() for part in line.split("=", 1))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:  # KEY=value  # comment
            value = value.split(" #", 1)[0].rstrip()
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def embedding_model_from_env() -> str | None:
    """The configured embedding model, or None when it is not set (or set to nothing)."""
    return os.environ.get(EMBEDDING_MODEL_ENV, "").strip() or None
