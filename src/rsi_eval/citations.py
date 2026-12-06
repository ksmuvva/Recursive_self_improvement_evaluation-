"""Citation precision: do a summary's citations point to the parts of the source that say it?

The work is split by what each side is good at.

Code (exact, "program of thought"):
1. Find every citation in the summary with the configured pattern, e.g.
   ``[AIR Question 36-40, 59-63]`` or ``[AIR Claimant ID]``, and attach it to the
   sentence it ends (the claim).
2. Expand each citation into source references: ``Question 36-40`` becomes Q36,
   Q37, ..., Q40. A range is capped, so a citation that covers half the source
   is flagged instead of expanded.
3. Fetch each referenced part of the source by its heading, and flag any that
   the source does not have.
4. Find the other parts of the source that share the most content words with
   the claim, so the judge can say where the claim *should* point.

Model (judgement, see ``citation_judge.py``): for each claim, decide which cited
parts support it, which do not, and which uncited parts should have been cited.

Code again: count the results into a precision figure per summary.

The citation format differs between use cases, so everything about it lives in
a JSON config (``rubric/citations.json``), not in this code.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from .cases import content_tokens, split_sentences

DEFAULT_CITATION_CONFIG = Path("rubric") / "citations.json"

Verdict = Literal["accurate", "partly_accurate", "inaccurate", "unsupported"]
VERDICTS: tuple[str, ...] = ("accurate", "partly_accurate", "inaccurate", "unsupported")


# --- configuration ------------------------------------------------------------------


@dataclass
class ReferenceKind:
    """One kind of thing a citation can point to, e.g. numbered questions or a named section."""

    name: str  # e.g. "question"
    pattern: re.Pattern  # matches one part of a citation body; numbered kinds capture (?P<numbers>...)
    label: str  # how a reference is written in reports: "Q{n}" or "Claimant ID"
    heading: re.Pattern  # matches the line that starts this part in the source text ((?P<n>...) if numbered)

    @property
    def numbered(self) -> bool:
        return "numbers" in self.pattern.groupindex


@dataclass
class CitationConfig:
    name: str
    citation: re.Pattern  # a whole citation; captures (?P<body>...)
    part_separator: re.Pattern  # splits a body into parts, e.g. "Question 36-40; Claimant ID"
    kinds: list[ReferenceKind]
    max_range: int = 30  # a citation that expands to more references than this is flagged, not expanded
    candidates: int = 4  # other source parts offered to the judge as possible better citations

    @classmethod
    def from_dict(cls, data: dict) -> CitationConfig:
        kinds = [
            ReferenceKind(
                name=k["name"], pattern=re.compile(k["pattern"], re.IGNORECASE), label=k["label"],
                heading=re.compile(k["source_heading"], re.IGNORECASE | re.MULTILINE),
            )
            for k in data["references"]
        ]
        return cls(
            name=data.get("name", "citations"),
            citation=re.compile(data["citation_pattern"]),
            part_separator=re.compile(data.get("part_separator", r";")),
            kinds=kinds,
            max_range=data.get("max_range", 30),
            candidates=data.get("candidates", 4),
        )


def load_citation_config(path: Path | None) -> CitationConfig | None:
    if path is None or not Path(path).is_file():
        return None
    return CitationConfig.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


# --- step 1 and 2: find and expand citations -----------------------------------------


@dataclass
class Claim:
    """One summary sentence and the references its citations point to."""

    id: str  # C1, C2, ...
    sentence: str  # as written, citations included
    text: str  # the sentence without its citations
    context: str  # the sentences just before it, for claims like "This may warrant review."
    citations: list[str]  # the citations as written
    refs: list[str] = field(default_factory=list)  # expanded, e.g. ["Q36", "Q37"]
    problems: list[str] = field(default_factory=list)  # found by code: unparsed, too wide, not in the source


def _numbers(spec: str) -> list[int] | None:
    """ "36-40, 59-63" -> [36..40, 59..63]; None if it is not a list of numbers and ranges."""
    out: list[int] = []
    for piece in re.split(r"[,&]|\band\b", spec):
        piece = piece.strip()
        if not piece:
            continue
        m = re.fullmatch(r"(\d+)\s*(?:-|–|to)\s*(\d+)", piece)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if hi < lo:
                return None
            out.extend(range(lo, hi + 1))
        elif piece.isdigit():
            out.append(int(piece))
        else:
            return None
    return out or None


def expand_citation(body: str, cfg: CitationConfig) -> tuple[list[str], list[str]]:
    """The references one citation body points to, and anything about it that could not be used."""
    refs, problems = [], []
    for part in (p.strip() for p in cfg.part_separator.split(body)):
        if not part:
            continue
        for kind in cfg.kinds:
            m = kind.pattern.fullmatch(part)
            if not m:
                continue
            if not kind.numbered:
                refs.append(kind.label)
                break
            nums = _numbers(m.group("numbers"))
            if nums is None:
                problems.append(f"'{part}' is not a valid list of numbers or ranges")
            elif len(nums) > cfg.max_range:
                problems.append(f"'{part}' covers {len(nums)} {kind.name}s, too many to be a precise citation")
            else:
                refs.extend(kind.label.format(n=n) for n in nums)
            break
        else:
            problems.append(f"'{part}' does not match any citation format in the config")
    return list(dict.fromkeys(refs)), problems


_FIELD_LABEL = re.compile(r"^[A-Z][\w'()/ -]{0,40}:\s+(?=\S)")


def find_claims(summary_text: str, cfg: CitationConfig) -> tuple[list[Claim], list[str]]:
    """Cited claims in order, and the substantial sentences that carry no citation.

    A citation that stands alone after a full stop ("Revenue rose. (p. 2)") belongs
    to the sentence before it.
    """
    # Citations are swapped for plain tokens while splitting, so punctuation inside a
    # citation ("(p. 2-3)") cannot split a sentence; they are put back afterwards.
    originals: list[str] = []

    def hide(m: re.Match) -> str:
        originals.append(m.group(0))
        return f"[CITE{len(originals) - 1:05d}]"

    hidden = cfg.citation.sub(hide, summary_text or "")
    units: list[tuple[str, str, list[re.Match]]] = []  # (sentence, claim text, citations)
    for piece in split_sentences(hidden):
        sentence = re.sub(r"\[CITE(\d{5})\]", lambda m: originals[int(m.group(1))], piece)
        found = list(cfg.citation.finditer(sentence))
        text = re.sub(r"\s+", " ", cfg.citation.sub(" ", sentence)).strip()
        text = _FIELD_LABEL.sub("", text)  # "Summary: The Applicant said ..." -> the claim itself
        if found and not text.strip(" .,;") and units:
            prev_sentence, prev_text, prev_found = units[-1]
            units[-1] = (f"{prev_sentence} {sentence}", prev_text, prev_found + found)
        else:
            units.append((sentence, text, found))

    claims, uncited, recent = [], [], []
    for sentence, text, found in units:
        if found:
            claim = Claim(id=f"C{len(claims) + 1}", sentence=sentence, text=text,
                          context=" ".join(recent[-2:]), citations=[m.group(0) for m in found])
            for m in found:
                refs, problems = expand_citation(m.group("body"), cfg)
                claim.refs += [r for r in refs if r not in claim.refs]
                claim.problems += problems
            claims.append(claim)
        elif len(text.split()) >= 6:
            uncited.append(text)
        if text:
            recent.append(text)
    return claims, uncited


# --- step 3 and 4: fetch the cited parts of the source ------------------------------


def source_parts(source_text: str, cfg: CitationConfig) -> dict[str, str]:
    """Every part of the source a citation can point to: reference label -> its text.

    A part starts at a line its kind's heading pattern matches and runs to the next
    line that starts any part, or to the next Markdown-style heading.
    """
    starts: list[tuple[int, str]] = []
    for kind in cfg.kinds:
        for m in kind.heading.finditer(source_text):
            label = kind.label.format(n=int(m.group("n"))) if kind.numbered else kind.label
            starts.append((m.start(), label))
    starts.sort()
    bounds = [m.start() for m in re.finditer(r"^#", source_text, re.MULTILINE)]
    parts: dict[str, str] = {}
    for i, (pos, label) in enumerate(starts):
        nxt = starts[i + 1][0] if i + 1 < len(starts) else len(source_text)
        nxt = min([b for b in bounds if b > pos] + [nxt])
        text = source_text[pos:nxt].strip()
        parts.setdefault(label, text)
    return parts


def best_candidates(claim: Claim, parts: dict[str, str], k: int) -> list[tuple[str, float]]:
    """The uncited parts that best match the claim's distinctive words.

    Words are weighted by how rare they are across the source's parts (IDF), so
    "Zandar" or "farmland" count for far more than "Applicant" or "said".
    """
    claim_toks = content_tokens(claim.text)
    if len(claim_toks) < 3:  # "This may warrant review." refers to the sentences before it
        claim_toks |= content_tokens(claim.context)
    part_toks = {label: content_tokens(text) for label, text in parts.items()}
    n = len(part_toks) or 1
    idf = {w: math.log((n + 1) / (1 + sum(w in toks for toks in part_toks.values()))) for w in claim_toks}
    total = sum(idf.values()) or 1.0
    scored = [(label, round(sum(idf[w] for w in claim_toks & toks) / total, 3))
              for label, toks in part_toks.items() if label not in claim.refs]
    return sorted((s for s in scored if s[1] > 0), key=lambda s: -s[1])[:k]


# --- step 5: the model's judgement, and the result -----------------------------------


class CitationJudgement(BaseModel):
    """The judge's answer for one claim."""

    verdict: Verdict = Field(description="accurate, partly_accurate, inaccurate or unsupported")
    supporting_refs: list[str] = Field(description="Cited references that support the claim")
    unsupporting_refs: list[str] = Field(description="Cited references that do not support it")
    should_cite: list[str] = Field(description="Uncited candidate references that support it and should be cited")
    reasoning: str = Field(description="Step-by-step check of the claim against each cited part")
    observation: str = Field(description="One sentence for the report; empty when the citation is accurate")


class CitationJudge(Protocol):
    async def judge(self, claim: Claim, cited: dict[str, str], candidates: dict[str, str]) -> CitationJudgement:
        ...


class ClaimResult(BaseModel):
    id: str
    sentence: str
    citations: list[str]
    refs: list[str]
    missing_refs: list[str] = Field(description="Cited references the source does not have")
    verdict: Verdict | Literal["not_judged"]
    supporting_refs: list[str]
    unsupporting_refs: list[str]
    should_cite: list[str]
    observation: str
    reasoning: str


class CitationReport(BaseModel):
    source_file: str
    summary_file: str
    config: str
    citations: int = Field(description="Citations found in the summary")
    cited_claims: int
    cited_refs: int = Field(description="References the citations point to, after expanding ranges")
    supporting_refs: int
    precision: float | None = Field(description="supporting_refs / cited_refs")
    accurate_claims: int
    claim_accuracy: float | None = Field(description="accurate claims / cited claims")
    by_verdict: dict[str, int]
    uncited_sentences: list[str]
    claims: list[ClaimResult]
    errors: list[str]

    @property
    def observations(self) -> list[ClaimResult]:
        return [c for c in self.claims if c.verdict != "accurate" or c.missing_refs or c.observation]


MAX_PARALLEL = 6


async def check_citations(
    source_file: str, summary_file: str, source_text: str, summary_text: str,
    cfg: CitationConfig, judge: CitationJudge | None, *, parallel: int = MAX_PARALLEL,
) -> CitationReport:
    claims, uncited = find_claims(summary_text, cfg)
    parts = source_parts(source_text, cfg)
    errors: list[str] = []
    if claims and not parts:
        errors.append("No part of the source matches the config's source headings, so no citation "
                      "can be checked. Check rubric/citations.json against the source text.")
    sem = asyncio.Semaphore(parallel)

    async def one(claim: Claim) -> ClaimResult:
        present = [r for r in claim.refs if r in parts]
        missing = [r for r in claim.refs if r not in parts]
        problems = list(claim.problems) + [f"cites {r}, which the source does not have" for r in missing]
        base = {"id": claim.id, "sentence": claim.sentence, "citations": claim.citations, "refs": claim.refs,
                "missing_refs": missing}
        if judge is None or not parts or not present:
            verdict = "unsupported" if parts and claim.refs and not present else "not_judged"
            return ClaimResult(**base, verdict=verdict, supporting_refs=[], unsupporting_refs=missing,
                               should_cite=[], observation="; ".join(problems), reasoning="")
        cands = {label: parts[label] for label, _ in best_candidates(claim, parts, cfg.candidates)}
        async with sem:
            try:
                j = await judge.judge(claim, {r: parts[r] for r in present}, cands)
            except Exception as exc:  # noqa: BLE001 - one failed call must not lose the rest
                errors.append(f"{claim.id}: {type(exc).__name__}: {exc}")
                return ClaimResult(**base, verdict="not_judged", supporting_refs=[], unsupporting_refs=missing,
                                   should_cite=[], observation="; ".join(problems), reasoning="")
        # Keep the judge to the references it was shown.
        supporting = [r for r in j.supporting_refs if r in present]
        unsupporting = [r for r in present if r not in supporting] + missing
        should = [r for r in j.should_cite if r in cands]
        verdict = j.verdict
        if verdict == "accurate" and (unsupporting or should):
            verdict = "partly_accurate"  # the counts disagree with "accurate": trust the counts
        observation = " ".join(x for x in [j.observation.strip(), "; ".join(problems)] if x)
        return ClaimResult(**base, verdict=verdict, supporting_refs=supporting, unsupporting_refs=unsupporting,
                           should_cite=should, observation=observation, reasoning=j.reasoning)

    results = list(await asyncio.gather(*(one(c) for c in claims)))
    return summarise(source_file, summary_file, cfg, sum(len(c.citations) for c in claims),
                     results, uncited, errors)


def summarise(source_file: str, summary_file: str, cfg: CitationConfig, n_citations: int,
              results: list[ClaimResult], uncited: list[str], errors: list[str]) -> CitationReport:
    judged = [r for r in results if r.verdict != "not_judged"]
    cited = sum(len(r.refs) for r in judged)
    supporting = sum(len(r.supporting_refs) for r in judged)
    accurate = sum(r.verdict == "accurate" for r in judged)
    return CitationReport(
        source_file=source_file, summary_file=summary_file, config=cfg.name, citations=n_citations,
        cited_claims=len(results), cited_refs=cited, supporting_refs=supporting,
        precision=round(supporting / cited, 3) if cited else None,
        accurate_claims=accurate, claim_accuracy=round(accurate / len(judged), 3) if judged else None,
        by_verdict={v: sum(r.verdict == v for r in results) for v in (*VERDICTS, "not_judged")},
        uncited_sentences=uncited, claims=results, errors=errors,
    )


def has_citations(summary_text: str | None, cfg: CitationConfig | None) -> bool:
    return bool(cfg and summary_text and cfg.citation.search(summary_text))
