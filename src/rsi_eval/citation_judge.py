"""The model side of citation precision, written as a DSPy program.

DSPy fits this step well: the judgement has typed inputs and outputs, so it is
written as a ``Signature`` (the task and its fields) instead of a hand-built
prompt, and ``dspy.ChainOfThought`` adds a reasoning field before the answer.
The same module can later be optimised with a DSPy optimiser, but only once
there are labelled examples (claims whose citation a person has checked); with
no labels, a "label-free" metric would only reward the model for agreeing with
itself, so no optimisation is done here.

The model runs with high reasoning effort by default: each claim needs careful
reading of every cited answer, and an error here is reported as fact.
"""

from __future__ import annotations

import json
from typing import Any, Literal

import dspy

from .citations import CitationJudgement, Claim

DEFAULT_REASONING_EFFORT = "high"


class CheckCitation(dspy.Signature):
    """Check whether a summary sentence's citation points to the parts of the source that say it.

    Read every cited part. A cited part supports the claim when it states, or
    directly shows, what the claim says (a fair paraphrase counts; a related
    topic does not). For a claim that flags something for review ("the accounts
    differ", "this may warrant review"), a cited part supports it when it shows
    the thing being flagged. Judge only the citation, not the summary's style.

    Verdicts:
    - accurate: every cited part supports the claim, and nothing important that
      the claim says is only found in an uncited part.
    - partly_accurate: the claim is supported, but some cited parts are
      irrelevant (citation too wide) or part of the claim is only found in an
      uncited candidate (citation too narrow).
    - inaccurate: no cited part supports the claim, but an uncited candidate does.
    - unsupported: neither the cited parts nor the candidates support the claim.
    """

    claim: str = dspy.InputField(desc="The summary sentence being checked, without its citation")
    context: str = dspy.InputField(desc="The summary sentences just before it, for claims that refer back")
    citation: str = dspy.InputField(desc="The citation exactly as written in the summary")
    cited_parts: str = dspy.InputField(desc="JSON object: each cited reference and its text in the source")
    candidate_parts: str = dspy.InputField(
        desc="JSON object: uncited parts of the source that share words with the claim (may be irrelevant)")

    verdict: Literal["accurate", "partly_accurate", "inaccurate", "unsupported"] = dspy.OutputField()
    supporting_refs: list[str] = dspy.OutputField(desc="Cited references that support the claim")
    unsupporting_refs: list[str] = dspy.OutputField(desc="Cited references that do not support it")
    should_cite: list[str] = dspy.OutputField(
        desc="Candidate references that support the claim and should have been cited")
    observation: str = dspy.OutputField(
        desc="One plain sentence for the report naming what is wrong with the citation; empty if accurate")


def make_lm(model: str, reasoning_effort: str | None = DEFAULT_REASONING_EFFORT, **lm_kwargs: Any) -> dspy.LM:
    """A DSPy language model for an OpenAI model name, with the given reasoning effort."""
    name = model if "/" in model else f"openai/{model}"
    if reasoning_effort:
        lm_kwargs["reasoning_effort"] = reasoning_effort
    return dspy.LM(name, **lm_kwargs)


class DSPyCitationJudge:
    """Judges one claim at a time with ``dspy.ChainOfThought(CheckCitation)``."""

    def __init__(self, model: str, reasoning_effort: str | None = DEFAULT_REASONING_EFFORT,
                 lm: Any = None, **lm_kwargs: Any):
        self.lm = lm if lm is not None else make_lm(model, reasoning_effort, **lm_kwargs)
        # An explicit written reasoning field (not only the model's hidden reasoning),
        # so the report can show how each verdict was reached.
        self.program = dspy.ChainOfThought(
            CheckCitation,
            rationale_field=dspy.OutputField(
                desc="Step by step: what the claim says, then for each cited part whether it says that"),
            rationale_field_type=str,
        )

    async def judge(self, claim: Claim, cited: dict[str, str], candidates: dict[str, str]) -> CitationJudgement:
        with dspy.context(lm=self.lm):
            out = await self.program.acall(
                claim=claim.text,
                context=claim.context or "(none)",
                citation=" ".join(claim.citations),
                cited_parts=json.dumps(cited, ensure_ascii=False, indent=1),
                candidate_parts=json.dumps(candidates, ensure_ascii=False, indent=1) if candidates else "{}",
            )
        return CitationJudgement(
            verdict=out.verdict,
            supporting_refs=list(out.supporting_refs or []),
            unsupporting_refs=list(out.unsupporting_refs or []),
            should_cite=list(out.should_cite or []),
            reasoning=str(getattr(out, "reasoning", "") or ""),
            observation=str(out.observation or ""),
        )
