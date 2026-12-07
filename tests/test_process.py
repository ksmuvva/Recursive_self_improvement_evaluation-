from rsi_eval import process


def test_process_summary_runs_rsi_eval_on_user_input(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr("rsi_eval.cli.main", lambda argv: seen.update(argv=argv, cwd=process.os.getcwd()))
    monkeypatch.setattr("sys.argv", ["process_summary", "--refine"])
    monkeypatch.chdir(tmp_path)

    process.main()

    assert seen["argv"] == ["--source", "User_input/Source", "--summaries", "User_input/summaries", "--refine"]
    assert seen["cwd"] == str(process.ROOT)  # so rsi-eval finds .env, tools/ and skills/
    assert (process.ROOT / "pyproject.toml").is_file()
