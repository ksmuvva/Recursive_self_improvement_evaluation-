"""Experimental: compare a summary with its source through the summary's own ontology.

Separate from the RSIEvaluator agent: it is not in tools/, changes no existing
score and writes its own report. Steps:

1. The chat model files the facts of the source and of the summary under the
   sections in experimental/ontology.json (each source fact with its question
   numbers, and marked key or minor).
2. For each in-scope section, the chat model labels every summary fact
   supported, contradicted or unsupported, and says which source facts the
   summary covers.
3. Plain counts give, per section and overall:
   faithfulness = supported / summary facts, coverage = covered key source facts /
   key source facts, and the number of contradictions. No 1-5 score.

Run:  python experimental/ontology_source_vs_summary.py              (every pair in User_input)
      python experimental/ontology_source_vs_summary.py SOURCE.json SUMMARY.json   (one pair)
With no files it does what process_summary does: PDFs in User_input/Source and
User_input/summaries become JSON in User_input/json, and each summary is paired
with its source. Settings come from the repo's .env.
Model: --model, else OPENAI_DEFAULT_MODEL. Reports: output/experimental_ontology_<summary>.json/.docx
"""

from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABELS = ("supported", "contradicted", "unsupported")


def _schema(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


FACTS = _schema({"facts": {"type": "array", "items": _schema({
    "section": {"type": "string"}, "fact": {"type": "string"},
    "questions": {"type": "array", "items": {"type": "integer"}}, "key": {"type": "boolean"}})}})
VERDICTS = _schema({
    "summary_facts": {"type": "array", "items": _schema({
        "id": {"type": "string"}, "label": {"type": "string", "enum": list(LABELS)},
        "source_ids": {"type": "array", "items": {"type": "string"}}, "note": {"type": "string"}})},
    "covered_source_ids": {"type": "array", "items": {"type": "string"}}})


class Judge:
    """Structured calls to the chat model. Pass ``client`` to use another (or a fake) one."""

    def __init__(self, model: str, client=None, effort: str | None = None):
        self.model, self.client, self.effort = model, client, effort

    async def ask(self, prompt: str, name: str, schema: dict) -> dict:
        if self.client is None:
            from openai import AsyncOpenAI
            self.client = AsyncOpenAI()
        extra = {"reasoning": {"effort": self.effort}} if self.effort else {}
        r = await self.client.responses.create(model=self.model, input=prompt, **extra, text={
            "format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}})
        return json.loads(r.output_text)


def _sections_text(onto: dict) -> str:
    return "\n".join(f"- {s['key']}: {s['holds']}" for s in onto["sections"])


async def extract(judge: Judge, onto: dict, text: str, side: str) -> list[dict]:
    """The facts of one document, filed under the ontology's sections, with ids S1.. or M1.."""
    rule = ("Each fact is one checkable statement. Give the interview question numbers it comes from. "
            "Mark key=true if a caseworker deciding the claim would need it, false for minor detail."
            if side == "source" else
            "Each fact is one checkable statement made by the summary. Ignore '[AIR Question n]' citations "
            "and 'Potential Review' notes. Set key=true and questions to the cited numbers, if any.")
    prompt = (f"File every fact in this {side} under one of these sections (use the key):\n"
              f"{_sections_text(onto)}\nSkip facts that fit no section. {rule}\n\n{side.upper()}:\n{text}")
    keys = {s["key"] for s in onto["sections"]}
    facts = [f for f in (await judge.ask(prompt, "facts", FACTS))["facts"] if f["section"] in keys]
    prefix = "S" if side == "source" else "M"
    return [dict(f, id=f"{prefix}{i}") for i, f in enumerate(facts, 1)]


async def compare(judge: Judge, section: dict, source: list[dict], summary: list[dict]) -> dict:
    if not summary:
        return {"summary_facts": [], "covered_source_ids": []}
    show = lambda fs: "\n".join(f"[{f['id']}] {f['fact']}" + (f" (Q{', Q'.join(map(str, f['questions']))})"
                                                               if f.get("questions") else "") for f in fs)
    prompt = (f"Section: {section['key']} ({section['holds']}).\n"
              "Label each SUMMARY fact against the SOURCE facts: supported (a source fact states it), "
              "contradicted (a source fact states otherwise), unsupported (no source fact states it). "
              "Give the source ids you relied on and a short note. Then list the source ids whose content "
              "the summary states correctly.\n\n"
              f"SOURCE FACTS:\n{show(source) or '(none)'}\n\nSUMMARY FACTS:\n{show(summary)}")
    return await judge.ask(prompt, "verdicts", VERDICTS)


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 3) if b else None


def score(source: list[dict], summary: list[dict], labels: dict[str, str], covered: set[str]) -> dict:
    counts = {k: sum(labels.get(f["id"]) == k for f in summary) for k in LABELS}
    key_src = [f for f in source if f["key"]]
    hit = sum(f["id"] in covered for f in key_src)
    return {"summary_facts": len(summary), **counts, "key_source_facts": len(key_src), "key_facts_covered": hit,
            "faithfulness": _ratio(counts["supported"], len(summary)), "coverage": _ratio(hit, len(key_src))}


async def evaluate(source_text: str, summary_text: str, judge: Judge, onto: dict) -> dict:
    src, summ = await asyncio.gather(extract(judge, onto, source_text, "source"),
                                     extract(judge, onto, summary_text, "summary"))
    scope = [s for s in onto["sections"] if s.get("in_scope", True)]
    by = lambda fs, k: [f for f in fs if f["section"] == k]
    results = await asyncio.gather(*(compare(judge, s, by(src, s["key"]), by(summ, s["key"])) for s in scope),
                                   return_exceptions=True)
    errors = [f"{s['key']}: {type(r).__name__}: {r}" for s, r in zip(scope, results) if isinstance(r, Exception)]
    labels, notes, covered = {}, {}, set()
    for r in (r for r in results if not isinstance(r, Exception)):
        covered |= set(r["covered_source_ids"])
        for v in r["summary_facts"]:
            labels[v["id"]], notes[v["id"]] = v["label"], (v["note"], v["source_ids"])
    keys = {s["key"] for s in scope}
    src, summ = [f for f in src if f["section"] in keys], [f for f in summ if f["section"] in keys]
    for f in summ:
        f["label"], (f["note"], f["source_ids"]) = labels.get(f["id"], "unjudged"), notes.get(f["id"], ("", []))
    for f in src:
        f["covered"] = f["id"] in covered
    return {"overall": score(src, summ, labels, covered),
            "sections": {s["key"]: score(by(src, s["key"]), by(summ, s["key"]), labels, covered) for s in scope},
            "skipped_sections": [s["key"] for s in onto["sections"] if not s.get("in_scope", True)],
            "summary_facts": summ, "source_facts": src, "errors": errors}


def _pct(x) -> str:
    return "n/a" if x is None else f"{x:.0%}"


try:  # the same look as the agent's other reports (falls back to plain HTML outside the repo)
    import sys
    sys.path.insert(0, str(HERE.parent / "src"))
    from rsi_eval.citation_consistency import PAGE_CSS
    from rsi_eval.semantic_judgment import SEMANTIC_CSS
    from rsi_eval.docx_report import html_to_docx
    from rsi_eval.env import load_env_file
except ImportError:
    PAGE_CSS = SEMANTIC_CSS = ""
    load_env_file = None

    def html_to_docx(page: str, path: Path) -> Path:  # outside the repo: no Word writer, keep the page
        path = Path(path).with_suffix(".html")
        path.write_text(page, encoding="utf-8")
        return path

LEVEL = {"supported": "good", "contradicted": "poor", "unsupported": "poor", "unjudged": "fair"}


def _level(x) -> str:
    return "fair" if x is None else "good" if x >= 0.9 else "fair" if x >= 0.7 else "poor"


def render_html(r: dict, title: str) -> str:
    e, o = html.escape, r["overall"]
    q = lambda f: ", ".join(f"Q{n}" for n in f.get("questions", []))
    tile = lambda label, val, lev: f'<div class="{lev}"><b>{val}</b> {label}</div>'
    tiles = (tile("Faithfulness", _pct(o["faithfulness"]), _level(o["faithfulness"]))
             + tile("Coverage of key facts", _pct(o["coverage"]), _level(o["coverage"]))
             + tile("Contradicted", o["contradicted"], "poor" if o["contradicted"] else "good")
             + tile("Unsupported", o["unsupported"], "poor" if o["unsupported"] else "good"))
    rows = "".join(f'<tr><th class="row">{e(k)}</th><td class="{_level(s["faithfulness"])}">{_pct(s["faithfulness"])}'
                   f'</td><td class="{_level(s["coverage"])}">{_pct(s["coverage"])}</td><td>{s["supported"]}/'
                   f'{s["summary_facts"]}</td><td>{s["key_facts_covered"]}/{s["key_source_facts"]}</td>'
                   f'<td class="{"poor" if s["contradicted"] else ""}">{s["contradicted"]}</td>'
                   f'<td class="{"poor" if s["unsupported"] else ""}">{s["unsupported"]}</td></tr>'
                   for k, s in r["sections"].items())
    facts = "".join(f'<tr><td class="n">{e(f["id"])}</td><td>{e(f["section"])}</td><td>{e(f["fact"])}</td>'
                    f'<td class="res {LEVEL.get(f["label"], "fair")}">{e(f["label"])}'
                    + (f'<span class="near">{e(f["note"])}</span>' if f["note"] else "") + "</td></tr>"
                    for f in r["summary_facts"])
    missed = "".join(f'<tr><td>{e(f["section"])}</td><td>{e(f["fact"])}</td><td class="num">{q(f)}</td></tr>'
                     for f in r["source_facts"] if f["key"] and not f["covered"])
    formulas = ('<div class="card"><h2>How these are calculated</h2><ul>'
                f'<li><b>Faithfulness</b> = supported summary facts ÷ all summary facts = {o["supported"]} ÷ '
                f'{o["summary_facts"]} = {_pct(o["faithfulness"])}</li>'
                f'<li><b>Coverage</b> = key source facts the summary states ÷ all key source facts = '
                f'{o["key_facts_covered"]} ÷ {o["key_source_facts"]} = {_pct(o["coverage"])}</li>'
                f'<li><b>Contradicted</b> = summary facts the source says otherwise = {o["contradicted"]}</li>'
                f'<li><b>Unsupported</b> = summary facts not found in the source = {o["unsupported"]}</li>'
                "</ul><p class=\"muted\">Each section below uses the same formulas on its own facts. "
                "Contradicted and unsupported are counts, not averaged, so one contradiction is never hidden. "
                "A fact the model could not judge still counts in \"all summary facts\".</p></div>")
    errors = "".join(f'<p class="poor">Not judged: {e(x)}</p>' for x in r.get("errors", []))
    skipped = f'<p class="muted">Skipped sections: {e(", ".join(r["skipped_sections"]))}</p>' if r.get(
        "skipped_sections") else ""
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>Experimental ontology check: {e(title)}</title><style>{PAGE_CSS}{SEMANTIC_CSS}"
            ".summary{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}.summary div{border:1px solid #d0d7de;"
            "border-radius:6px;padding:8px 14px}.summary b{display:block;font-size:20px}</style></head><body><main>"
            f"<h1>Experimental ontology check: {e(title)}</h1>"
            '<p class="muted">Facts from the source and the summary are filed under the summary\'s sections and '
            "compared section by section. Faithfulness = supported summary facts / all summary facts. Coverage = "
            "key source facts the summary states / all key source facts. Separate from the main evaluation; "
            f'no 1-5 score.</p><div class="summary">{tiles}</div>{formulas}{errors}{skipped}'
            '<div class="card"><h2>By section</h2><table class="sim"><thead><tr><th>Section</th><th>Faithfulness'
            "</th><th>Coverage</th><th>Supported</th><th>Key facts covered</th><th>Contradicted</th>"
            f"<th>Unsupported</th></tr></thead><tbody>{rows}</tbody></table></div>"
            '<div class="card"><h2>Summary facts and verdicts</h2><table class="sent"><thead><tr><th class="n">#'
            f"</th><th>Section</th><th>Summary fact</th><th>Verdict</th></tr></thead><tbody>{facts}</tbody>"
            '</table></div><div class="card"><h2>Key source facts the summary leaves out</h2>'
            + (f'<table class="sent"><thead><tr><th>Section</th><th>Source fact</th><th>Questions</th></tr></thead>'
               f"<tbody>{missed}</tbody></table>" if missed else '<p class="good">None</p>')
            + "</div></main></body></html>\n")


def user_input_pairs() -> list[tuple[Path, Path]]:
    """(source, summary) for every summary in User_input, paired as process_summary pairs them."""
    from rsi_eval.inventory import build_inventory
    from rsi_eval.process import convert_inputs

    source_dir, summary_dir = convert_inputs()
    inv = build_inventory(source_dir, summary_dir)
    return [(src.path, summary_dir / rel) for src in inv.sources for rel in inv.suggested_pairs.get(src.rel, [])]


async def run_one(source: Path, summary: Path, judge: Judge, onto: dict, out: Path) -> None:
    read = lambda f: Path(f).read_text(encoding="utf-8-sig")
    result = await evaluate(read(source), read(summary), judge, onto)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"experimental_ontology_{Path(summary).stem}"
    (out / f"{stem}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    html_to_docx(render_html(result, Path(summary).name), out / f"{stem}.docx")
    o = result["overall"]
    print(f"{Path(summary).name}: faithfulness {_pct(o['faithfulness'])}, coverage {_pct(o['coverage'])}, "
          f"contradictions {o['contradicted']} -> {out / stem}.docx")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("source", nargs="?", help="leave out both files to run every pair in User_input")
    p.add_argument("summary", nargs="?")
    p.add_argument("--model")
    p.add_argument("--ontology", default=HERE / "ontology.json", type=Path)
    p.add_argument("--out", default=Path("output"), type=Path)
    a = p.parse_args()
    if bool(a.source) != bool(a.summary):
        raise SystemExit("Give both SOURCE and SUMMARY, or neither to run everything in User_input.")
    if load_env_file:
        load_env_file(HERE.parent / ".env")  # the repo's .env; settings already in the shell win
    a.model = a.model or os.getenv("OPENAI_DEFAULT_MODEL")
    if not a.model:
        raise SystemExit("Set --model or OPENAI_DEFAULT_MODEL (in .env).")
    onto = json.loads(a.ontology.read_text(encoding="utf-8"))
    judge = Judge(a.model, effort=os.getenv("OPENAI_REASONING_EFFORT") or None)
    if a.source:
        pairs = [(Path(a.source), Path(a.summary))]
    else:
        os.chdir(HERE.parent)  # User_input and output/ are in the repo folder
        pairs = user_input_pairs()
        if not pairs:
            raise SystemExit("No summary in User_input/summaries is paired with a source in User_input/Source.")
    asyncio.run(run_all(pairs, judge, onto, a.out))


async def run_all(pairs, judge: Judge, onto: dict, out: Path) -> None:
    """Every pair in one event loop: the client's connections belong to the loop they were opened in."""
    for source, summary in pairs:
        await run_one(source, summary, judge, onto, out)


if __name__ == "__main__":
    main()
