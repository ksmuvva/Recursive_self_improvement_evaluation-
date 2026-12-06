import json

from rsi_eval.inventory import build_inventory
from rsi_eval.runner import RunSettings, build_manifest


def test_manifest_contains_originals_text_inventory_and_memory(sample_dirs, tmp_path):
    (tmp_path / "memories").mkdir()
    (tmp_path / "memories" / "memory_summary.md").write_text("- a lesson")
    settings = RunSettings(*sample_dirs, state_dir=tmp_path)
    inv = build_inventory(*sample_dirs)
    keys = {str(k) for k in build_manifest(inv, settings, with_memory=True).entries}
    assert "inputs/sources/solar_report.md" in keys
    assert "inputs/text/summaries/solar_report_Run2_summary.txt.txt" in keys
    assert "inputs/inventory.json" in keys
    assert "memories/memory_summary.md" in keys
    no_memory = {str(k) for k in build_manifest(inv, settings, with_memory=False).entries}
    assert not any(k.startswith("memories/") for k in no_memory)


def test_inventory_json_lists_pairs(sample_dirs):
    data = build_inventory(*sample_dirs).to_json()
    json.dumps(data)
    assert data["suggested_pairs"]["solar_report.md"] == [
        "solar_report_Run1_summary.txt", "solar_report_Run2_summary.txt"]
