"""What goes into the agent's workspace, independent of where the workspace lives.

Both modes give the agent the same files at the same paths:

- ``inputs/inventory.json``, ``inputs/sources/``, ``inputs/summaries/``
- ``inputs/text/sources/``, ``inputs/text/summaries/`` (plain text of every file)
- ``output/refined/`` (empty, for refined summaries)
- ``memories/`` (sandbox mode only: the SDK memory files from earlier runs)

Files are copied in as bytes, so the user's folders can live anywhere on disk and
the agent can never change the originals.
"""

from __future__ import annotations

import json
from pathlib import Path

from .inventory import Inventory, text_path_for

MEMORIES_DIR = "memories"
EMPTY_DIRS = ("output/refined",)


def workspace_files(
    inv: Inventory, state_dir: Path, with_sdk_memory: bool
) -> dict[str, bytes]:
    files: dict[str, bytes] = {
        "inputs/inventory.json": json.dumps(inv.to_json(), indent=2).encode(),
    }
    for kind, items in (("sources", inv.sources), ("summaries", inv.summaries)):
        for f in items:
            files[f"inputs/{kind}/{Path(f.rel).as_posix()}"] = f.path.read_bytes()
            text = f.text if f.text else f"[could not read this file: {f.error}]"
            files[f"inputs/text/{kind}/{Path(text_path_for(f.rel)).as_posix()}"] = text.encode()
    memories = state_dir / MEMORIES_DIR
    if with_sdk_memory and memories.is_dir():
        for path in sorted(p for p in memories.rglob("*") if p.is_file()):
            files[f"{MEMORIES_DIR}/{path.relative_to(memories).as_posix()}"] = path.read_bytes()
    return files


def write_workspace(root: Path, files: dict[str, bytes]) -> None:
    """Materialise the workspace in a plain folder (local mode)."""
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    for rel in EMPTY_DIRS:
        (root / rel).mkdir(parents=True, exist_ok=True)
