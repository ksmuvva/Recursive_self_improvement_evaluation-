from rsi_eval.inventory import build_inventory, parse_run


def test_parse_run():
    assert parse_run("contract_Run2_summary") == 2
    assert parse_run("run 10 summary") == 10
    assert parse_run("Run_3_summary_contract") == 3
    assert parse_run("summary") is None


def test_sample_pairing(sample_dirs):
    inv = build_inventory(*sample_dirs)
    assert inv.suggested_pairs == {
        "leave_policy.json": ["leave_policy_Run1_summary.json"],
        "solar_report.md": ["solar_report_Run1_summary.txt", "solar_report_Run2_summary.txt"],
    }
    assert inv.unmatched_summaries == []
    assert all(s.text for s in inv.sources + inv.summaries)


def test_single_source_takes_all_summaries(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "sum").mkdir()
    (tmp_path / "src" / "doc.txt").write_text("source")
    (tmp_path / "sum" / "Run1_summary.txt").write_text("a")
    (tmp_path / "sum" / "Run2_summary.txt").write_text("b")
    inv = build_inventory(tmp_path / "src", tmp_path / "sum")
    assert inv.suggested_pairs == {"doc.txt": ["Run1_summary.txt", "Run2_summary.txt"]}


def test_unmatched_and_unsupported(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "sum").mkdir()
    (tmp_path / "src" / "alpha.txt").write_text("a")
    (tmp_path / "src" / "beta.txt").write_text("b")
    (tmp_path / "sum" / "gamma_Run1_summary.txt").write_text("g")
    (tmp_path / "sum" / "image.png").write_bytes(b"\x89PNG")
    inv = build_inventory(tmp_path / "src", tmp_path / "sum")
    assert inv.unmatched_summaries == ["gamma_Run1_summary.txt"]
    assert inv.skipped == ["summaries/image.png"]
