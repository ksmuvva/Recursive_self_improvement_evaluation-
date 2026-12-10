"""The model side of citation precision: one call to the chat model per claim.

The judgement has typed inputs and outputs, so the model answers in a strict
JSON schema: the verdict can only be one of the four verdicts, and the lists of
references are lists. A ``reasoning`` field comes first in the schema, so the
model writes how it reached the verdict before giving it, and the report can
show that reasoning.

The prompt is not optimised automatically: that needs labelled examples (claims
whose citation a person has checked). With no labels, a "label-free" metric
would only reward the model for agreeing with itself.

The model runs with high reasoning effort by default: each claim needs careful
reading of every cited answer, and an error here is reported as fact.
"""

from __future__ import annotations

import json
from typing import Any

from .citations import CitationJudgement, Claim

DEFAULT_REASONING_EFFORT = "high"
VERDICTS = ["accurate", "partly_accurate", "inaccurate", "unsupported"]

CITATION_RULES = """Check whether a summary sentence's citation points to the parts of the source that say it.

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
- unsupported: neither the cited parts nor the candidates support the claim."""

CITATION_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["reasoning", "verdict", "supporting_refs", "unsupporting_refs", "should_cite", "observation"],
    "properties": {
        "reasoning": {"type": "string", "description":
                      "Step by step: what the claim says, then for each cited part whether it says that"},
        "verdict": {"type": "string", "enum": VERDICTS},
        "supporting_refs": {"type": "array", "items": {"type": "string"},
                            "description": "Cited references that support the claim"},
        "unsupporting_refs": {"type": "array", "items": {"type": "string"},
                              "description": "Cited references that do not support it"},
        "should_cite": {"type": "array", "items": {"type": "string"},
                        "description": "Candidate references that support the claim and should have been cited"},
        "observation": {"type": "string", "description":
                        "One plain sentence for the report naming what is wrong with the citation; empty if accurate"},
    },
}


async def ask_json(client: Any, model: str, effort: str | None, prompt: str, name: str,
                   schema: dict[str, Any]) -> dict[str, Any]:
    """One Responses API call whose answer must match ``schema`` (strict JSON schema)."""
    extra = {"reasoning": {"effort": effort}} if effort else {}
    response = await client.responses.create(
        model=model, input=prompt,
        text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}}, **extra)
    return json.loads(response.output_text)


def citation_prompt(claim: Claim, cited: dict[str, str], candidates: dict[str, str]) -> str:
    return (f"{CITATION_RULES}\n\n"
            f"CLAIM (the summary sentence being checked, without its citation):\n{claim.text}\n\n"
            f"CONTEXT (the summary sentences just before it, for claims that refer back):\n"
            f"{claim.context or '(none)'}\n\n"
            f"CITATION (exactly as written in the summary):\n{' '.join(claim.citations)}\n\n"
            "CITED PARTS (each cited reference and its text in the source):\n"
            f"{json.dumps(cited, ensure_ascii=False, indent=1)}\n\n"
            "CANDIDATE PARTS (uncited parts of the source that share words with the claim; may be irrelevant):\n"
            f"{json.dumps(candidates, ensure_ascii=False, indent=1) if candidates else '{}'}")


class OpenAICitationJudge:
    """Judges one claim at a time with the chat model (OpenAI Responses API, strict JSON)."""

    def __init__(self, model: str, client: Any = None, effort: str | None = DEFAULT_REASONING_EFFORT):
        self.model, self.effort, self._client = model, effort, client

    async def judge(self, claim: Claim, cited: dict[str, str], candidates: dict[str, str]) -> CitationJudgement:
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI()
        out = await ask_json(self._client, self.model, self.effort, citation_prompt(claim, cited, candidates),
                             "citation_check", CITATION_SCHEMA)
        return CitationJudgement(
            verdict=out["verdict"],
            supporting_refs=list(out.get("supporting_refs") or []),
            unsupporting_refs=list(out.get("unsupporting_refs") or []),
            should_cite=list(out.get("should_cite") or []),
            reasoning=str(out.get("reasoning") or ""),
            observation=str(out.get("observation") or ""),
        )
