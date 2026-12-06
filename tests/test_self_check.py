from types import SimpleNamespace

from reports import good_report

from rsi_eval.inventory import build_inventory
from rsi_eval.self_check import EvalContext, finish_when_accepted, validate


def ctx(sample_dirs, **kw):
    return EvalContext(inventory=build_inventory(*sample_dirs), **kw)


def test_good_report_passes(sample_dirs):
    assert validate(good_report(), ctx(sample_dirs)) == []


def test_invented_quote_is_caught(sample_dirs):
    r = good_report()
    r.evaluations[0].runs[1].issues[0].source_quote = "the array exceeded every forecast"
    problems = validate(r, ctx(sample_dirs))
    assert len(problems) == 1 and "source_quote is not in the source" in problems[0]


def test_quote_tolerates_whitespace_case_and_smart_quotes(sample_dirs):
    r = good_report()
    r.evaluations[0].runs[1].issues[0].summary_quote = "Beat  its\nproduction   FORECAST"
    assert validate(r, ctx(sample_dirs)) == []
    r.evaluations[0].runs[1].issues[0].source_quote = "about 8 percent below ... 565 MWh"
    assert validate(r, ctx(sample_dirs)) == []


def test_every_summary_must_be_accounted_for(sample_dirs):
    r = good_report()
    r.evaluations.pop()  # drop leave_policy
    problems = validate(r, ctx(sample_dirs))
    assert any("Source 'leave_policy.json'" in p for p in problems)
    assert any("Summary 'leave_policy_Run1_summary.json'" in p for p in problems)
    r.unmatched_sources = ["leave_policy.json"]
    r.unmatched_summaries = ["leave_policy_Run1_summary.json"]
    assert validate(r, ctx(sample_dirs)) == []


def test_multiple_runs_need_comparison_and_trend(sample_dirs):
    r = good_report()
    r.evaluations[0].comparisons = []
    r.evaluations[0].trend = None
    problems = validate(r, ctx(sample_dirs))
    assert any("no run comparisons" in p for p in problems)
    assert any("no trend" in p for p in problems)


def test_scores_out_of_range(sample_dirs):
    r = good_report()
    r.evaluations[1].runs[0].scores[0].score = 9
    assert any("use 1 to 5" in p for p in validate(r, ctx(sample_dirs)))


def test_refined_summaries_rejected_when_refine_off(sample_dirs):
    r = good_report()
    r.refined_summaries = ["refined/solar_report_Run3_summary.md"]
    assert any("refining is off" in p for p in validate(r, ctx(sample_dirs)))


def test_refined_summary_is_checked_against_written_file(sample_dirs, tmp_path):
    r = good_report()
    name = "refined/solar_report_Run3_summary.md"
    r.refined_summaries = [name]
    r.evaluations[0].runs.append(r.evaluations[0].runs[0].model_copy(update={"summary_file": name, "run": 3}))
    r.evaluations[0].comparisons.append(r.evaluations[0].comparisons[0].model_copy(
        update={"run_a": "solar_report_Run1_summary.txt", "run_b": name}))
    c = ctx(sample_dirs, refine=True, workspace_root=tmp_path)
    assert any("was not found" in p for p in validate(r, c))
    (tmp_path / "output" / "refined").mkdir(parents=True)
    # The refined run reuses Run1's evidence, so write Run1's text: its quotes must be found in it.
    run1 = sample_dirs[1] / "solar_report_Run1_summary.txt"
    (tmp_path / "output" / name).write_text(run1.read_text())
    assert validate(r, c) == []


def test_stop_only_after_acceptance(sample_dirs):
    c = ctx(sample_dirs)
    wrapper = SimpleNamespace(context=c)
    result = [SimpleNamespace(tool=SimpleNamespace(name="submit_evaluation"))]
    assert finish_when_accepted(wrapper, result).is_final_output is False
    c.accepted = good_report()
    out = finish_when_accepted(wrapper, result)
    assert out.is_final_output is True and out.final_output is c.accepted
