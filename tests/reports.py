"""Report builders shared by the tests."""

from rsi_eval.report import (
    CriterionScore,
    ScoreCandidate,
    EvaluationReport,
    Issue,
    PairwiseComparison,
    RunEvaluation,
    SourceEvaluation,
)


METRICS = ("coherence", "fluency", "relevance", "consistency")


def score(criterion: str, value: int) -> CriterionScore:
    other = value - 1 if value > 1 else value + 1
    return CriterionScore(
        criterion=criterion,
        score=value,
        reasoning=[f"Worked through the {criterion} steps.", "Collected the evidence."],
        candidates=[
            ScoreCandidate(score=value, case_for="Matches the anchor.", case_against="Small doubt."),
            ScoreCandidate(score=other, case_for="Possible.", case_against="Anchor does not fit."),
        ],
        rationale=f"{value} fits the anchor best.",
    )


def _scores(consistency: int) -> list[CriterionScore]:
    return [score(m, consistency if m == "consistency" else 4) for m in METRICS]


def good_report() -> EvaluationReport:
    return EvaluationReport(
        evaluations=[
            SourceEvaluation(
                source_file="solar_report.md",
                runs=[
                    RunEvaluation(summary_file="solar_report_Run1_summary.txt", run=1,
                                  scores=_scores(5), verdict="pass", issues=[]),
                    RunEvaluation(
                        summary_file="solar_report_Run2_summary.txt", run=2, scores=_scores(2),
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
                                    scores=_scores(5), verdict="pass", issues=[])],
                comparisons=[], trend=None,
            ),
        ],
        unmatched_sources=[], unmatched_summaries=[], refined_summaries=[],
        self_critique="Re-checked every quote against the text files.",
        lessons=["Check numeric claims against the source first."],
    )
