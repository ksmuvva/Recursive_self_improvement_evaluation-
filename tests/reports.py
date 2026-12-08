"""Report builders shared by the tests."""

from rsi_eval.report import (
    CriterionScore,
    EvaluationReport,
    Finding,
    Issue,
    PairwiseComparison,
    RunEvaluation,
    ScoreCandidate,
    SourceEvaluation,
)


METRICS = ("coherence", "fluency", "relevance", "consistency")


def f(label, severity="none", summary=None, source=None, note=None) -> Finding:
    if note is None:  # a major or critical finding must say what it changes for the reader
        note = "Checked. Reader impact: a reader would believe something the source does not say." \
            if severity in ("major", "critical") else "Checked."
    return Finding(label=label, severity=severity, summary_quote=summary, source_quote=source, note=note)


def score(criterion: str, value: int, findings: list[Finding] | None = None) -> CriterionScore:
    other = value - 1 if value > 1 else value + 1
    return CriterionScore(
        criterion=criterion,
        findings=findings or [],
        reasoning=[f"Worked through the {criterion} steps.", "Collected the evidence."],
        candidates=[
            ScoreCandidate(score=value, case_for="Matches the anchor.", case_against="Small doubt."),
            ScoreCandidate(score=other, case_for="Possible.", case_against="Anchor does not fit."),
        ],
        score=value,
        rationale=f"{value} fits the anchor best.",
    )


# Evidence for the sample files. Each "4" has one minor finding; each "5" has none.
SOLAR_SRC = {
    "array": "connected 120 households to a shared 400 kW array",
    "output": "the array produced 520 MWh, about 8 percent below the forecast of 565 MWh",
    "savings": "saved an average of 14 percent on their electricity bills",
    "low_income": "saved 22 percent on average because of an added subsidy",
    "expand": "expand the scheme to 300 households next year, subject to a grid capacity study",
    "battery": "Battery storage was considered but postponed because of cost.",
}


def _solar_run1() -> list[CriterionScore]:
    s = SOLAR_SRC
    return [
        score("coherence", 4, [f("transition", "minor", "Expansion to 300 households is planned")]),
        score("fluency", 4, [f("word_choice", "minor", "thanks to a subsidy")]),
        score("relevance", 4, [
            f("covered", summary="linked 120 households to a 400 kW shared array", source=s["array"]),
            f("covered", summary="it generated 520 MWh", source=s["output"]),
            f("missing", "minor", source=s["battery"]),
        ]),
        score("consistency", 5, [
            f("supported", summary="The Riverside solar pilot linked 120 households to a 400 kW shared array",
              source=s["array"]),
            f("supported", summary="In its first year it generated 520 MWh, 8 percent under forecast",
              source=s["output"]),
            f("supported", summary="Households saved 14 percent on average", source=s["savings"]),
            f("supported", summary="low-income households saved 22 percent", source=s["low_income"]),
            f("supported", summary="Expansion to 300 households is planned, pending a grid capacity study",
              source=s["expand"]),
        ]),
    ]


def _solar_run2() -> list[CriterionScore]:
    s = SOLAR_SRC
    return [
        score("coherence", 4, [f("transition", "minor", "Households saved about 14 percent on bills")]),
        score("fluency", 4, [f("word_choice", "minor", "beat its production forecast")]),
        score("relevance", 4, [
            f("covered", summary="connected 120 homes to a 400 kW array", source=s["array"]),
            f("under_emphasised", "minor", summary="beat its production forecast", source=s["output"]),
        ]),
        score("consistency", 2, [
            f("supported", summary="The Riverside solar pilot connected 120 homes to a 400 kW array",
              source=s["array"]),
            f("contradicted", "major", summary="beat its production forecast", source=s["output"]),
            f("supported", summary="Households saved about 14 percent on bills", source=s["savings"]),
            f("implied_unflagged", "major", summary="The council will expand to 300 households next year",
              source=s["expand"]),
            f("contradicted", "major", summary="install battery storage", source=s["battery"]),
        ]),
    ]


def _leave_run1() -> list[CriterionScore]:
    src = {
        "paid": "entitled to 26 weeks of paid parental leave at full pay",
        "unpaid": "A further 13 weeks may be taken unpaid.",
        "start": "Leave can start up to two weeks before the expected birth or adoption date.",
        "notice": "Employees must give eight weeks' notice in writing",
    }
    return [
        score("coherence", 4, [f("transition", "minor", "Eight weeks' written notice is required")]),
        score("fluency", 4, [f("punctuation", "minor", "plus up to 13 unpaid weeks, starting up to two weeks")]),
        score("relevance", 4, [
            f("covered", summary="26 weeks of fully paid parental leave", source=src["paid"]),
            f("missing", "minor", source="to their manager and to HR"),
        ]),
        score("consistency", 5, [
            f("supported", summary="Employees with six months' service get 26 weeks of fully paid parental leave",
              source=src["paid"]),
            f("supported", summary="plus up to 13 unpaid weeks", source=src["unpaid"]),
            f("supported", summary="starting up to two weeks before the birth or adoption", source=src["start"]),
            f("supported", summary="Eight weeks' written notice is required", source=src["notice"]),
        ]),
    ]


def good_report() -> EvaluationReport:
    return EvaluationReport(
        evaluations=[
            SourceEvaluation(
                source_file="solar_report.md",
                runs=[
                    RunEvaluation(summary_file="solar_report_Run1_summary.txt", run=1,
                                  scores=_solar_run1(), verdict="pass", issues=[]),
                    RunEvaluation(
                        summary_file="solar_report_Run2_summary.txt", run=2, scores=_solar_run2(),
                        verdict="fail",
                        issues=[
                            Issue(kind="contradiction",
                                  summary_quote="beat its production forecast",
                                  source_quote="about 8 percent below the forecast of 565 MWh",
                                  explanation="Output was below forecast."),
                            Issue(kind="hallucination",
                                  summary_quote="install battery storage",
                                  source_quote="Battery storage was considered but postponed because of cost.",
                                  explanation="Storage was postponed."),
                        ],
                    ),
                ],
                comparisons=[
                    PairwiseComparison(
                        run_a="solar_report_Run1_summary.txt", run_b="solar_report_Run2_summary.txt",
                        relation="materially_different", shared_points=["120 households"],
                        only_in_a=["low-income savings"], only_in_b=["battery storage"],
                        contradictions=["forecast"], better_run="solar_report_Run1_summary.txt",
                        explanation="Run2 adds two errors.",
                    )
                ],
                trend="Quality drops from Run1 to Run2.",
            ),
            SourceEvaluation(
                source_file="leave_policy.json",
                runs=[RunEvaluation(summary_file="leave_policy_Run1_summary.json", run=1,
                                    scores=_leave_run1(), verdict="pass", issues=[])],
                comparisons=[], trend=None,
            ),
        ],
        unmatched_sources=[], unmatched_summaries=[], refined_summaries=[],
        self_critique="Re-checked every quote against the text files.",
        lessons=["Check numeric claims against the source first."],
    )
