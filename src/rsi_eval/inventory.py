"""Scan the source and summary folders and suggest which summaries belong to which source.

The pairing here is only a *hint* for the agent. The agent sees every file and can
override the suggestion if the names are misleading; the self-check then makes
sure every summary was either evaluated or reported as unmatched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .documents import extract_text, is_supported

_RUN_RE = re.compile(r"run[\s_\-]*(\d+)", re.IGNORECASE)
_SUMMARY_WORD_RE = re.compile(r"summar(y|ies|ise|ize|ised|ized)", re.IGNORECASE)


@dataclass
class InputFile:
    path: Path  # original file on the host
    rel: str  # path relative to its input folder, e.g. "contract.pdf"
    text: str | None = None
    error: str | None = None


@dataclass
class SummaryFile(InputFile):
    run: int | None = None


@dataclass
class Inventory:
    sources: list[InputFile] = field(default_factory=list)
    summaries: list[SummaryFile] = field(default_factory=list)
    # source rel -> summary rels (ordered by run number)
    suggested_pairs: dict[str, list[str]] = field(default_factory=dict)
    unmatched_summaries: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # unsupported formats

    def source_text(self, rel: str) -> str | None:
        return next((s.text for s in self.sources if s.rel == rel), None)

    def summary_text(self, rel: str) -> str | None:
        return next((s.text for s in self.summaries if s.rel == rel), None)

    def to_json(self) -> dict:
        return {
            "sources": [_describe(s) for s in self.sources],
            "summaries": [{**_describe(s), "run": s.run} for s in self.summaries],
            "suggested_pairs": self.suggested_pairs,
            "unmatched_summaries": self.unmatched_summaries,
            "skipped_unsupported_files": self.skipped,
        }


def _describe(f: InputFile) -> dict:
    return {
        "file": f.rel,
        "text_file": text_path_for(f.rel),
        "chars": len(f.text or ""),
        "error": f.error,
    }


def text_path_for(rel: str) -> str:
    """Name of the extracted-text copy of an input file inside the workspace."""
    return rel + ".txt"


def parse_run(name: str) -> int | None:
    match = _RUN_RE.search(name)
    return int(match.group(1)) if match else None


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _summary_base(stem: str) -> str:
    base = _RUN_RE.sub(" ", stem)
    base = _SUMMARY_WORD_RE.sub(" ", base)
    return _norm(base)


def _scan(folder: Path) -> tuple[list[Path], list[str]]:
    files, skipped = [], []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        if path.name.startswith("."):
            continue
        (files if is_supported(path) else skipped).append(path)
    return files, [p.relative_to(folder).as_posix() for p in skipped]


def _load(path: Path, folder: Path, cls=InputFile, **extra):
    item = cls(path=path, rel=path.relative_to(folder).as_posix(), **extra)
    try:
        item.text = extract_text(path)
        if not item.text:
            item.error = "no text could be extracted (scanned PDF or empty file?)"
    except Exception as exc:  # keep going; the agent is told about the error
        item.error = f"{type(exc).__name__}: {exc}"
    return item


def build_inventory(source_dir: Path, summary_dir: Path) -> Inventory:
    inv = Inventory()
    src_paths, src_skipped = _scan(source_dir)
    sum_paths, sum_skipped = _scan(summary_dir)
    inv.skipped = [f"sources/{s}" for s in src_skipped] + [f"summaries/{s}" for s in sum_skipped]
    inv.sources = [_load(p, source_dir) for p in src_paths]
    inv.summaries = [
        _load(p, summary_dir, SummaryFile, run=parse_run(p.stem)) for p in sum_paths
    ]
    _suggest_pairs(inv)
    return inv


def _suggest_pairs(inv: Inventory) -> None:
    source_keys = {s.rel: _norm(Path(s.rel).stem) for s in inv.sources}
    pairs: dict[str, list[SummaryFile]] = {s.rel: [] for s in inv.sources}

    for summary in inv.summaries:
        base = _summary_base(Path(summary.rel).stem)
        match = _best_source(base, source_keys)
        if match is None and len(inv.sources) == 1:
            match = inv.sources[0].rel  # one source: every summary belongs to it
        if match is None:
            inv.unmatched_summaries.append(summary.rel)
        else:
            pairs[match].append(summary)

    inv.suggested_pairs = {
        src: [s.rel for s in sorted(sums, key=lambda s: (s.run is None, s.run or 0, s.rel))]
        for src, sums in pairs.items()
    }


def _best_source(base: str, source_keys: dict[str, str]) -> str | None:
    if not base:
        return None
    exact = [rel for rel, key in source_keys.items() if key == base]
    if exact:
        return exact[0]
    # Fall back to the longest source name contained in the summary name (or vice versa).
    contained = [
        (len(key), rel) for rel, key in source_keys.items() if key and (key in base or base in key)
    ]
    return max(contained)[1] if contained else None
