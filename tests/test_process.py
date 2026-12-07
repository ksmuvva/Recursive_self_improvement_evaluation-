import json
from pathlib import Path

from rsi_eval import process


def test_process_summary_runs_rsi_eval_on_the_converted_user_input(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr("rsi_eval.cli.main", lambda argv: seen.update(argv=argv, cwd=process.os.getcwd()))
    # Do not touch the real User_input: the conversion itself is tested below.
    monkeypatch.setattr(process, "convert_inputs",
                        lambda: (Path("User_input/json/Source"), Path("User_input/json/summaries")))
    monkeypatch.setattr("sys.argv", ["process_summary", "--refine"])
    monkeypatch.chdir(tmp_path)

    process.main()

    assert seen["argv"] == ["--source", "User_input/json/Source", "--summaries", "User_input/json/summaries",
                            "--refine"]
    assert seen["cwd"] == str(process.ROOT)  # so rsi-eval finds .env, tools/ and skills/
    assert (process.ROOT / "pyproject.toml").is_file()


def test_convert_inputs_copies_non_pdf_files_and_clears_old_output(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "User_input/Source").mkdir(parents=True)
    (tmp_path / "User_input/summaries").mkdir(parents=True)
    (tmp_path / "User_input/Source/case.json").write_text(json.dumps({"text": "x"}), encoding="utf-8")
    (tmp_path / "User_input/summaries/case_run1.txt").write_text("A summary.", encoding="utf-8")
    stale = tmp_path / "User_input/json/summaries/old_run9.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")

    source, summaries = process.convert_inputs()

    assert (source / "case.json").is_file()
    assert (summaries / "case_run1.txt").read_text(encoding="utf-8") == "A summary."
    assert not stale.exists()  # a file removed from User_input does not linger in the copy
