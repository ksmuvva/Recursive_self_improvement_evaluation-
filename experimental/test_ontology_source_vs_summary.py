"""Tests for the experimental ontology check, with a scripted model (no API key needed).

Run:  python -m pytest experimental -q
"""

import asyncio
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ontology_source_vs_summary as m  # noqa: E402

ONTO = json.loads((HERE / "ontology.json").read_text(encoding="utf-8"))


def fact(section, text, q=(), key=True):
    return {"section": section, "fact": text, "questions": list(q), "key": key}


class Fake:
    """Answers each call from ``source``/``summary`` facts and ``verdicts[section]``; records the prompts."""

    def __init__(self, source, summary, verdicts=None, fail=()):
        self.source, self.summary, self.verdicts, self.fail, self.prompts = source, summary, verdicts or {}, fail, []
        self.responses = self

    async def create(self, model, input, text, **_):
        self.prompts.append(input)
        if text["format"]["name"] == "facts":
            out = {"facts": self.source if "SOURCE:" in input else self.summary}
        else:
            section = input.split("Section: ", 1)[1].split(" ", 1)[0]
            if section in self.fail:
                raise RuntimeError("model down")
            out = self.verdicts.get(section, {"summary_facts": [], "covered_source_ids": []})
        return type("R", (), {"output_text": json.dumps(out)})()


def v(*items, covered=()):
    return {"summary_facts": [{"id": i, "label": lab, "source_ids": [], "note": n} for i, lab, n in items],
            "covered_source_ids": list(covered)}


def run(fake, onto=ONTO):
    return asyncio.run(m.evaluate("SOURCE TEXT", "SUMMARY TEXT", m.Judge("fake", client=fake), onto))


# The ontology file

def test_ontology_has_the_twelve_summary_sections():
    keys = [s["key"] for s in ONTO["sections"]]
    assert len(keys) == 12 == len(set(keys))
    assert {"basis_of_claim", "current_fear_of_harm", "background", "internal_relocation", "future_fear"} <= set(keys)


# Scoring

def test_invented_passport_is_unsupported_and_lowers_faithfulness():
    fake = Fake([fact("documentation", "Has an ARC", [5])],
                [fact("documentation", "Has an ARC", [5]), fact("documentation", "Has a passport")],
                {"documentation": v(("M1", "supported", ""), ("M2", "unsupported", "no passport"), covered=["S1"])})
    r = run(fake)
    assert r["overall"]["faithfulness"] == 0.5 and r["overall"]["coverage"] == 1.0
    assert [f["label"] for f in r["summary_facts"]] == ["supported", "unsupported"]


def test_contradiction_is_counted_and_shown():
    fake = Fake([fact("partner_and_children", "Two children")], [fact("partner_and_children", "Three children")],
                {"partner_and_children": v(("M1", "contradicted", "two, not three"))})
    r = run(fake)
    assert r["overall"]["contradicted"] == 1 and r["overall"]["faithfulness"] == 0.0
    assert "two, not three" in m.render_html(r, "t")


def test_left_out_key_fact_lowers_coverage_and_is_listed_with_its_question():
    fake = Fake([fact("background", "Father killed 10 Sept 2023", [47]), fact("background", "Lived in Libya", [25])],
                [fact("background", "Father killed 10 Sept 2023", [47])],
                {"background": v(("M1", "supported", ""), covered=["S1"])})
    r = run(fake)
    assert r["overall"]["coverage"] == 0.5
    page = m.render_html(r, "t")
    assert "Lived in Libya" in page and "Q25" in page


def test_minor_facts_and_unknown_ids_do_not_count_towards_coverage():
    fake = Fake([fact("background", "Key fact", [1]), fact("background", "Size of the land", [103], key=False)],
                [fact("background", "Key fact")],
                {"background": v(("M1", "supported", ""), covered=["S1", "S2", "S99"])})
    o = run(fake)["overall"]
    assert (o["key_source_facts"], o["key_facts_covered"], o["coverage"]) == (1, 1, 1.0)


def test_a_section_the_summary_leaves_empty_needs_no_model_call_and_is_uncovered():
    fake = Fake([fact("internal_relocation", "Cannot relocate", [78])], [])
    r = run(fake)
    assert len(fake.prompts) == 2  # only the two extraction calls
    assert r["sections"]["internal_relocation"]["coverage"] == 0.0
    assert r["overall"]["faithfulness"] is None and "n/a" in m.render_html(r, "t")


def test_a_fact_the_model_skips_is_unjudged_and_not_counted_as_supported():
    fake = Fake([fact("background", "A")], [fact("background", "A"), fact("background", "B")],
                {"background": v(("M1", "supported", ""), covered=["S1"])})
    r = run(fake)
    assert [f["label"] for f in r["summary_facts"]] == ["supported", "unjudged"]
    assert r["overall"]["faithfulness"] == 0.5


def test_facts_in_unknown_sections_are_dropped():
    fake = Fake([fact("journey", "Lived in Italy")], [fact("made_up_section", "Something")])
    r = run(fake)
    assert r["source_facts"] == [] and r["summary_facts"] == []


# Scope

def test_out_of_scope_sections_are_skipped_and_reported():
    onto = json.loads(json.dumps(ONTO))
    next(s for s in onto["sections"] if s["key"] == "documentation")["in_scope"] = False
    fake = Fake([fact("documentation", "Has an ARC")], [fact("documentation", "Has a passport")])
    r = run(fake, onto)
    assert "documentation" not in r["sections"] and r["skipped_sections"] == ["documentation"]
    assert r["summary_facts"] == [] and r["overall"]["summary_facts"] == 0


# Failures

def test_one_failed_section_is_reported_and_the_others_are_still_scored():
    fake = Fake([fact("background", "A"), fact("future_fear", "B")],
                [fact("background", "A"), fact("future_fear", "B")],
                {"background": v(("M1", "supported", ""), covered=["S1"])}, fail=("future_fear",))
    r = run(fake)
    assert r["sections"]["background"]["faithfulness"] == 1.0
    assert r["errors"] == ["future_fear: RuntimeError: model down"]
    assert [f["label"] for f in r["summary_facts"]] == ["supported", "unjudged"]
    assert "Not judged" in m.render_html(r, "t")


def test_a_failed_extraction_stops_the_run():
    class Broken(Fake):
        async def create(self, **k):
            raise RuntimeError("no key")
    with pytest.raises(RuntimeError):
        run(Broken([], []))


# Prompts and report

def test_prompts_name_every_section_and_the_summary_prompt_ignores_review_notes():
    fake = Fake([], [])
    run(fake)
    src, summ = (p for p in fake.prompts if "SOURCE:" in p), (p for p in fake.prompts if "SUMMARY:" in p)
    src, summ = next(src), next(summ)
    assert all(s["key"] in src for s in ONTO["sections"])
    assert "question numbers" in src and "Potential Review" in summ


def test_report_escapes_text_from_the_documents():
    fake = Fake([], [fact("background", "<script>x</script>")], {"background": v(("M1", "unsupported", "<b>"))})
    page = m.render_html(run(fake), "<t>")
    assert "<script>" not in page and "&lt;script&gt;" in page


def test_command_line_writes_both_reports(tmp_path, monkeypatch):
    (tmp_path / "src.json").write_text("{}", encoding="utf-8")
    (tmp_path / "sum.json").write_text("{}", encoding="utf-8")
    fake = Fake([fact("age", "28")], [fact("age", "28")], {"age": v(("M1", "supported", ""), covered=["S1"])})
    real = m.Judge
    monkeypatch.setattr(m, "Judge", lambda model, effort=None: real(model, client=fake))
    monkeypatch.setattr(sys, "argv", ["x", str(tmp_path / "src.json"), str(tmp_path / "sum.json"),
                                      "--model", "fake", "--out", str(tmp_path / "out")])
    m.main()
    out = json.loads((tmp_path / "out" / "experimental_ontology_sum.json").read_text(encoding="utf-8"))
    assert out["overall"]["faithfulness"] == 1.0
    assert (tmp_path / "out" / "experimental_ontology_sum.docx").is_file()
    assert (tmp_path / "out" / "experimental_ontology_sum.html").is_file()


def test_with_no_files_it_pairs_everything_in_user_input(tmp_path, monkeypatch):
    fixtures = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "interview"
    for name, folder in (("Source", "sources"), ("summaries", "summaries")):
        (tmp_path / "User_input" / name).mkdir(parents=True)
        for f in (fixtures / folder).iterdir():
            (tmp_path / "User_input" / name / f.name).write_bytes(f.read_bytes())
    monkeypatch.chdir(tmp_path)
    pairs = m.user_input_pairs()
    assert [(s.name, t.name) for s, t in pairs] == [
        ("Source-0000-1111-2222-3333.json", "Summary-0000-1111-2222-3333._run1.json")]
    assert all("json" in s.parts for pair in pairs for s in pair)  # the converted copies are used

    fake = Fake([fact("age", "28")], [fact("age", "28")], {"age": v(("M1", "supported", ""), covered=["S1"])})
    real = m.Judge
    monkeypatch.setattr(m, "Judge", lambda model, effort=None: real(model, client=fake))
    monkeypatch.setattr(m.os, "chdir", lambda p: None)  # stay in tmp_path, not the repo
    monkeypatch.setattr(sys, "argv", ["x", "--model", "fake", "--out", str(tmp_path / "out")])
    m.main()
    assert (tmp_path / "out" / "experimental_ontology_Summary-0000-1111-2222-3333._run1.docx").is_file()


def test_one_file_alone_is_refused(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["x", "src.json", "--model", "fake"])
    try:
        m.main()
    except SystemExit as e:
        assert "both" in str(e)
    else:
        raise AssertionError("expected SystemExit")


class LoopBound(Fake):
    """Like the real client: its connections belong to the event loop of its first call."""

    loop = None

    async def create(self, *args, **kwargs):
        here = asyncio.get_running_loop()
        self.loop = self.loop or here
        if here is not self.loop:
            raise RuntimeError("Event loop is closed")
        return await super().create(*args, **kwargs)


def test_every_pair_in_user_input_gets_its_report(tmp_path, monkeypatch):
    for name in ("src.json", "run1.json", "run2.json", "run3.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    pairs = [(tmp_path / "src.json", tmp_path / f"run{n}.json") for n in (1, 2, 3)]
    fake = LoopBound([fact("age", "28")], [fact("age", "28")], {"age": v(("M1", "supported", ""), covered=["S1"])})
    real = m.Judge
    monkeypatch.setattr(m, "Judge", lambda model, effort=None: real(model, client=fake))
    monkeypatch.setattr(m, "user_input_pairs", lambda: pairs)
    monkeypatch.setattr(m.os, "chdir", lambda p: None)
    monkeypatch.setattr(sys, "argv", ["x", "--model", "fake", "--out", str(tmp_path / "out")])
    m.main()
    for n in (1, 2, 3):
        assert (tmp_path / "out" / f"experimental_ontology_run{n}.docx").is_file()


def test_report_shows_the_formulas_with_the_numbers():
    fake = Fake([fact("age", "28"), fact("age", "born 1998")], [fact("age", "28")],
                {"age": v(("M1", "supported", ""), covered=["S1"])})
    page = m.render_html(run(fake), "t")
    assert "How these are calculated" in page
    assert page.index("How these are calculated") < page.index("By section")  # at the very top
    assert "supported summary facts ÷ all summary facts = 1 ÷ 1 = 100%" in page
    assert "key source facts the summary states ÷ all key source facts = 1 ÷ 2 = 50%" in page
