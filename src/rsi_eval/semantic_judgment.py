"""Semantic judgment: how close in meaning are a source's summary runs?

Each run's text is turned into an embedding (a vector) and every pair of runs is
compared with cosine similarity. 1 means the runs mean almost the same; the
lower the figure, the more they differ. The runs are compared with each other
only, never with the source.

There is no vector database or embedding store: vectors live in memory for the
length of one run and are then dropped. The cosine is plain Python. The bands
that turn a cosine into words ("Almost the same", "Low similarity", ...) are in
``rubric/semantic_judgment.json`` so they can be changed without code.

Two levels:

- **Overall**: the whole of Run1 against the whole of Run2. Two summaries of the
  same source usually score high here, so this alone hides where runs differ.
- **Sentence by sentence**: each sentence is matched to its closest sentence in
  the other run. That gives the average sentence similarity and the coverage
  (share of sentences with a real match) in both directions, and lists the
  sentences that are only in one run. Citations and short "Label: value" fields
  are left out first.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape
from itertools import combinations
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, Field

from .cases import is_metadata_field, split_sentences
from .env import EMBEDDING_MODEL_ENV, embedding_model_from_env

DEFAULT_SEMANTIC_CONFIG = Path("rubric") / "semantic_judgment.json"

SKIPPED_NO_MODEL = (f"Semantic judgment did not run: {EMBEDDING_MODEL_ENV} is not set in .env, so the "
                    "summary runs were not compared by meaning. This is not an error. Set it (for example "
                    f"{EMBEDDING_MODEL_ENV}=text-embedding-3-small) to turn the tool on.")


def resolve_embedding_model(cli_model: str | None = None) -> str | None:
    """The embedding model to use: --embedding-model, else OPENAI_EMBEDDING_MODEL, else None (tool off)."""
    return (cli_model or "").strip() or embedding_model_from_env()


# --- settings ------------------------------------------------------------------------


@dataclass
class Band:
    min: float
    label: str
    level: str = ""  # good / fair / poor: the colour in the reports
    meaning: str = ""


DEFAULT_BANDS = [
    Band(0.90, "Almost the same", "good", "The runs say almost the same thing."),
    Band(0.75, "Similar", "good", "Same overall meaning, some wording or detail differs."),
    Band(0.60, "Partly similar", "fair", "Same topic, but the runs differ in what they say. Worth a look."),
    Band(0.50, "Low similarity", "poor", "The runs differ a lot in meaning."),
    Band(-1.0, "Very low similarity", "poor", "The runs say different things."),
]


DEFAULT_SENTENCE_BANDS = [
    Band(0.85, "Same meaning", "good", "The other run says the same thing."),
    Band(0.70, "Similar / reworded", "fair", "The other run says something close, worded or detailed differently."),
    Band(-1.0, "No real match", "poor", "Only in this run: the other run has no sentence that says this."),
]


def _bands(raw: list[dict] | None, default: list[Band]) -> list[Band]:
    bands = [Band(float(b["min"]), str(b["label"]), str(b.get("level", "")), str(b.get("meaning", "")))
             for b in raw or []] or list(default)
    return sorted(bands, key=lambda b: b.min, reverse=True)


def _pick(bands: list[Band], cosine: float) -> Band:
    for b in bands:
        if cosine >= b.min:
            return b
    return bands[-1]


@dataclass
class SemanticConfig:
    # The embedding model is not set here: it comes from OPENAI_EMBEDDING_MODEL (.env) or
    # --embedding-model, and when neither is set the tool does not run. No default model.
    model: str = ""
    strip_citations: bool = True  # citations are compared by citation_consistency, not here
    max_words_per_chunk: int = 2000  # longer texts are embedded in chunks and averaged
    bands: list[Band] = field(default_factory=lambda: list(DEFAULT_BANDS))  # whole run vs whole run
    sentence_bands: list[Band] = field(default_factory=lambda: list(DEFAULT_SENTENCE_BANDS))
    match_min: float = 0.70  # a sentence "has a match" when its closest sentence reaches this

    @classmethod
    def from_dict(cls, data: dict) -> SemanticConfig:
        return cls(strip_citations=bool(data.get("strip_citations", True)),
                   max_words_per_chunk=int(data.get("max_words_per_chunk", 2000)),
                   bands=_bands(data.get("bands"), DEFAULT_BANDS),
                   sentence_bands=_bands(data.get("sentence_bands"), DEFAULT_SENTENCE_BANDS),
                   match_min=float(data.get("match_min", 0.70)))

    def band(self, cosine: float) -> Band:
        return _pick(self.bands, cosine)

    def sentence_band(self, cosine: float) -> Band:
        return _pick(self.sentence_bands, cosine)


def load_semantic_config(path: Path | None) -> SemanticConfig:
    """The settings file, or the defaults when there is none."""
    if path is None or not Path(path).is_file():
        return SemanticConfig()
    return SemanticConfig.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


# --- text to vectors -------------------------------------------------------------------


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector per text, in order."""


class OpenAIEmbedder:
    """Embeddings from the OpenAI API (reads OPENAI_API_KEY). Vectors are cached in memory for one run only."""

    def __init__(self, model: str, client: Any = None):
        self.model = model
        self._client = client
        self._cache: dict[str, list[float]] = {}

    async def embed(self, texts: list[str]) -> list[list[float]]:
        missing = list(dict.fromkeys(t for t in texts if t not in self._cache))
        if missing:
            if self._client is None:
                from openai import AsyncOpenAI

                self._client = AsyncOpenAI()
            for start in range(0, len(missing), 256):  # stay well under the API's inputs-per-call limit
                batch = missing[start:start + 256]
                resp = await self._client.embeddings.create(model=self.model, input=batch)
                for item in sorted(resp.data, key=lambda d: d.index):
                    self._cache[batch[item.index]] = list(item.embedding)
        return [self._cache[t] for t in texts]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


# --- what gets compared ----------------------------------------------------------------


@dataclass
class RunText:
    label: str  # "Run1"
    summary_file: str
    sentences: list[str]  # the statements that are compared

    @property
    def text(self) -> str:
        return " ".join(self.sentences)


def prepare_run(label: str, summary_file: str, text: str, citation_pattern: re.Pattern | None = None) -> RunText:
    """The run's statements, without citations (when a pattern is given) and without short metadata fields."""
    if citation_pattern is not None:
        text = citation_pattern.sub(" ", text)
    sentences = [re.sub(r"\s+", " ", s).strip() for s in split_sentences(text)]
    sentences = [s for s in sentences if len(s.split()) >= 3 and not is_metadata_field(s)]
    return RunText(label, summary_file, sentences)


def chunks(sentences: list[str], max_words: int) -> list[str]:
    """Sentences grouped into pieces of at most ``max_words`` words (a longer sentence is its own piece)."""
    out: list[str] = []
    cur: list[str] = []
    n = 0
    for s in sentences:
        w = len(s.split())
        if cur and n + w > max_words:
            out.append(" ".join(cur))
            cur, n = [], 0
        cur.append(s)
        n += w
    if cur:
        out.append(" ".join(cur))
    return out


async def run_vector(run: RunText, embedder: Embedder, max_words: int) -> list[float]:
    """One vector for the whole run: the chunk vectors averaged, weighted by their word counts."""
    pieces = chunks(run.sentences, max_words)
    vectors = await embedder.embed(pieces)
    if len(vectors) == 1:
        return vectors[0]
    weights = [len(p.split()) for p in pieces]
    total = sum(weights)
    return [sum(w * v[i] for w, v in zip(weights, vectors)) / total for i in range(len(vectors[0]))]


# --- the result ------------------------------------------------------------------------


class SentenceMatch(BaseModel):
    sentence: str
    closest: str = Field(description="The closest sentence in the other run")
    cosine: float
    band: str
    level: str


class PairSimilarity(BaseModel):
    run_a: str
    run_b: str
    cosine: float = Field(description="Cosine similarity of the two runs' embeddings, -1 to 1 (1 = same meaning)")
    band: str
    level: str
    meaning: str
    # Sentence by sentence: each sentence of one run against its closest sentence in the other
    a_to_b: list[SentenceMatch] = Field(default_factory=list)
    b_to_a: list[SentenceMatch] = Field(default_factory=list)
    avg_a_to_b: float | None = None
    avg_b_to_a: float | None = None
    coverage_a: float | None = Field(default=None, description="Share of run A's sentences with a match in run B")
    coverage_b: float | None = Field(default=None, description="Share of run B's sentences with a match in run A")

    @property
    def only_in_a(self) -> list[SentenceMatch]:
        return [m for m in self.a_to_b if m.level == "poor"]

    @property
    def only_in_b(self) -> list[SentenceMatch]:
        return [m for m in self.b_to_a if m.level == "poor"]


class SemanticReport(BaseModel):
    source_file: str
    runs: list[str] = Field(description="Run labels in order, e.g. Run1, Run2")
    summary_files: list[str]
    model: str
    pairs: list[PairSimilarity]
    lowest: PairSimilarity | None = Field(description="The pair of runs that differ the most")
    bands: list[dict]
    sentence_bands: list[dict] = Field(default_factory=list)
    match_min: float = 0.70
    page: str | None = None
    errors: list[str] = Field(default_factory=list)


def closest_matches(sentences: list[str], vectors: list[list[float]], other: list[str],
                    other_vectors: list[list[float]], cfg: SemanticConfig) -> list[SentenceMatch]:
    """Each sentence with its closest sentence in the other run, and the band of that cosine."""
    out = []
    for s, v in zip(sentences, vectors):
        best, j = max(((cosine(v, w), j) for j, w in enumerate(other_vectors)), default=(0.0, -1))
        band = cfg.sentence_band(best)
        out.append(SentenceMatch(sentence=s, closest=other[j] if j >= 0 else "", cosine=round(best, 4),
                                 band=band.label, level=band.level))
    return out


def _avg(matches: list[SentenceMatch]) -> float | None:
    return round(sum(m.cosine for m in matches) / len(matches), 4) if matches else None


def _coverage(matches: list[SentenceMatch], match_min: float) -> float | None:
    return round(sum(m.cosine >= match_min for m in matches) / len(matches), 4) if matches else None


async def judge_runs(source_file: str, runs: list[RunText], embedder: Embedder,
                     cfg: SemanticConfig) -> SemanticReport:
    """Embed every run and compare every pair of runs (Run1 vs Run2, Run1 vs Run3, Run2 vs Run3, ...),
    as wholes and sentence by sentence."""
    pairs: list[PairSimilarity] = []
    errors: list[str] = []
    try:
        vectors = {r.label: await run_vector(r, embedder, cfg.max_words_per_chunk) for r in runs}
        sent_vectors = {r.label: await embedder.embed(r.sentences) for r in runs}
        for a, b in combinations(runs, 2):
            c = round(cosine(vectors[a.label], vectors[b.label]), 4)
            band = cfg.band(c)
            a_to_b = closest_matches(a.sentences, sent_vectors[a.label], b.sentences, sent_vectors[b.label], cfg)
            b_to_a = closest_matches(b.sentences, sent_vectors[b.label], a.sentences, sent_vectors[a.label], cfg)
            pairs.append(PairSimilarity(
                run_a=a.label, run_b=b.label, cosine=c, band=band.label, level=band.level, meaning=band.meaning,
                a_to_b=a_to_b, b_to_a=b_to_a, avg_a_to_b=_avg(a_to_b), avg_b_to_a=_avg(b_to_a),
                coverage_a=_coverage(a_to_b, cfg.match_min), coverage_b=_coverage(b_to_a, cfg.match_min)))
    except Exception as exc:  # noqa: BLE001 - report it rather than stop the whole evaluation
        errors.append(f"{type(exc).__name__}: {exc}")
    return SemanticReport(
        source_file=source_file, runs=[r.label for r in runs], summary_files=[r.summary_file for r in runs],
        model=getattr(embedder, "model", "") or cfg.model, pairs=pairs,
        lowest=min(pairs, key=lambda p: p.cosine) if pairs else None,
        bands=[{"min": b.min, "label": b.label, "level": b.level, "meaning": b.meaning} for b in cfg.bands],
        sentence_bands=[{"min": b.min, "label": b.label, "level": b.level, "meaning": b.meaning}
                        for b in cfg.sentence_bands],
        match_min=cfg.match_min, errors=errors,
    )


# --- the page -------------------------------------------------------------------------

PAGE_CSS = """
body { font: 13px/1.4 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; color:#1f2328; margin:0;
       background:#f6f8fa; }
main { padding: 20px; } h1 { font-size: 20px; margin: 0 0 4px; } .muted { color:#59636e; }
.card { background:#fff; border:1px solid #d0d7de; border-radius:6px; padding:10px 14px; margin:10px 0; }
"""

# Only the tables, so the main report can include them without restyling its page.
SEMANTIC_CSS = """
.good { background:#e9f7ef; color:#1e8449; } .fair { background:#fef5e7; color:#b9770e; }
.poor { background:#fdecea; color:#c0392b; }
table.sim { border-collapse:collapse; font-size:12.5px; margin:8px 0; background:#fff; }
.sim th, .sim td { border:1px solid #c8ced4; padding:5px 9px; text-align:center; vertical-align:top; }
.sim thead th, .sim th.row { background:#e8ecef; font-weight:600; }
.sim td.left { text-align:left; }
.sim td b { display:block; font-size:15px; }
.tiles { display:flex; gap:10px; flex-wrap:wrap; margin:10px 0; }
.tiles div { background:#fff; border:1px solid #d0d7de; border-radius:6px; padding:8px 14px; }
.tiles b { display:block; font-size:20px; }
.sheet { overflow:auto; max-height:70vh; border:1px solid #9aa4ae; background:#fff; margin:8px 0; }
table.sent { border-collapse:collapse; font-size:12.5px; min-width:100%; }
.sent th, .sent td { border:1px solid #c8ced4; padding:4px 7px; vertical-align:top; text-align:left; }
.sent thead th { position:sticky; top:0; background:#e8ecef; font-weight:600; }
.sent td.n { background:#e8ecef; color:#59636e; text-align:right; width:30px; }
.sent td.num { text-align:right; font-family: ui-monospace, Menlo, Consolas, monospace; }
"""


def _e(x: Any) -> str:
    return escape(str(x), quote=True)


def matrix_table(rep: SemanticReport) -> str:
    """Every run against every run; each cell is the cosine and its band."""
    by_pair = {frozenset((p.run_a, p.run_b)): p for p in rep.pairs}
    head = "<tr><th></th>" + "".join(f"<th>{_e(r)}</th>" for r in rep.runs) + "</tr>"
    rows = []
    for a in rep.runs:
        cells = []
        for b in rep.runs:
            if a == b:
                cells.append('<td class="muted">1.00</td>')
                continue
            p = by_pair.get(frozenset((a, b)))
            cells.append(f'<td class="{_e(p.level)}"><b>{p.cosine:.2f}</b>{_e(p.band)}</td>' if p
                         else '<td class="muted">n/a</td>')
        rows.append(f'<tr><th class="row">{_e(a)}</th>{"".join(cells)}</tr>')
    return f'<table class="sim"><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table>'


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def _num(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def pair_tiles(p: PairSimilarity) -> str:
    tiles = [("Overall similarity", f"{p.cosine:.2f}", p.band),
             (f"Avg sentence similarity {p.run_a}→{p.run_b}", _num(p.avg_a_to_b), ""),
             (f"Avg sentence similarity {p.run_b}→{p.run_a}", _num(p.avg_b_to_a), ""),
             (f"Coverage of {p.run_a} in {p.run_b}", _pct(p.coverage_a), ""),
             (f"Coverage of {p.run_b} in {p.run_a}", _pct(p.coverage_b), ""),
             (f"Only in {p.run_a}", str(len(p.only_in_a)), ""),
             (f"Only in {p.run_b}", str(len(p.only_in_b)), "")]
    return '<div class="tiles">' + "".join(
        f"<div><b>{_e(v)}</b>{_e(k)}" + (f'<br><span class="{_e(p.level)}">{_e(extra)}</span>' if extra else "")
        + "</div>" for k, v, extra in tiles) + "</div>"


def sentence_table(matches: list[SentenceMatch], this: str, other: str) -> str:
    head = (f'<tr><th class="n">#</th><th>{_e(this)} sentence</th><th>Closest sentence in {_e(other)}</th>'
            "<th>Cosine</th><th>Match</th></tr>")
    rows = [f'<tr><td class="n">{i}</td><td>{_e(m.sentence)}</td><td>{_e(m.closest)}</td>'
            f'<td class="num">{m.cosine:.2f}</td><td class="{_e(m.level)}">{_e(m.band)}</td></tr>'
            for i, m in enumerate(matches, 1)]
    return f'<div class="sheet"><table class="sent"><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table></div>'


def pair_section(p: PairSimilarity) -> str:
    only = "".join(
        f"<p><b>Only in {_e(run)}</b> (no real match in the other run):</p><ul>"
        + "".join(f"<li>{_e(m.sentence)} <span class=muted>(closest {m.cosine:.2f})</span></li>" for m in items)
        + "</ul>" for run, items in ((p.run_a, p.only_in_a), (p.run_b, p.only_in_b)) if items)
    return (f'<div class="card"><h3>{_e(p.run_a)} vs {_e(p.run_b)}</h3>{pair_tiles(p)}'
            f"<p>{_e(p.meaning)}</p>{only}"
            f"<h4>{_e(p.run_a)} sentence by sentence</h4>{sentence_table(p.a_to_b, p.run_a, p.run_b)}"
            f"<details><summary>{_e(p.run_b)} sentence by sentence</summary>"
            f"{sentence_table(p.b_to_a, p.run_b, p.run_a)}</details></div>")


def bands_table(rep: SemanticReport, sentence: bool = False) -> str:
    rows, upper = [], None
    for b in (rep.sentence_bands if sentence else rep.bands):
        rng = f"{b['min']:.2f} and above" if upper is None else f"{max(b['min'], -1):.2f} to {upper:.2f}"
        if b["min"] <= -1:
            rng = f"below {upper:.2f}" if upper is not None else "any"
        rows.append(f'<tr><td class="{_e(b["level"])}">{_e(b["label"])}</td><td>{_e(rng)}</td>'
                    f'<td class="left">{_e(b["meaning"])}</td></tr>')
        upper = b["min"]
    return ('<table class="sim"><thead><tr><th>Band</th><th>Cosine</th><th>What it means</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>")


def render_page(rep: SemanticReport, generated_at: str | None = None) -> str:
    stamp = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    files = ", ".join(f"{r}: {f}" for r, f in zip(rep.runs, rep.summary_files))
    parts = [f"<h1>Semantic judgment: {_e(' vs '.join(rep.runs))}</h1>",
             f'<div class="muted">Source: {_e(rep.source_file)} · {_e(files)} · embeddings: {_e(rep.model)}'
             f" · generated {_e(stamp)}</div>",
             ('<p class="muted">Each run is turned into an embedding and every pair of runs is compared by '
              "cosine similarity (1 = same meaning). The runs are compared with each other only, not with the "
              "source. Citations are left out. Each sentence is also matched to its closest sentence in the "
              "other run: coverage is the share of sentences with a match (closest cosine "
              f"{rep.match_min:.2f} or more). Cosine shows closeness of meaning; it does not reliably catch "
              "contradictions (\"cut costs\" and \"raised costs\" can score high) or say which run is "
              "right.</p>")]
    if rep.lowest is not None:
        parts.append(f'<div class="card"><b>Most different pair:</b> {_e(rep.lowest.run_a)} vs '
                     f"{_e(rep.lowest.run_b)}, cosine {rep.lowest.cosine:.2f} ({_e(rep.lowest.band)}). "
                     f"{_e(rep.lowest.meaning)}</div>")
    if rep.errors:
        parts.append('<div class="card poor"><b>Errors:</b> ' + _e("; ".join(rep.errors)) + "</div>")
    parts += ["<h2>Overall similarity, every pair of runs</h2>", matrix_table(rep)]
    parts += ["<h2>Sentence by sentence</h2>"] + [pair_section(p) for p in rep.pairs]
    parts += ["<h2>Bands</h2><p>Whole run vs whole run:</p>", bands_table(rep),
              "<p>One sentence vs its closest sentence:</p>", bands_table(rep, sentence=True),
              '<p class="muted">Bands are set in rubric/semantic_judgment.json; tune them on real runs.</p>']
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>Semantic judgment: {_e(rep.source_file)}</title><style>{PAGE_CSS}{SEMANTIC_CSS}</style>"
            f"</head><body><main>{''.join(parts)}</main></body></html>\n")
