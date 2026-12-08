import pytest

from rsi_eval.agent import AgentOptions, build_agent
from rsi_eval.discovery import ToolLoadError, list_skills, load_tools, skills_capability


def test_empty_folders_give_nothing(tmp_path):
    assert load_tools(tmp_path) == []
    assert skills_capability(tmp_path) is None
    assert load_tools(tmp_path / "missing") == []


def test_repo_tools_and_skills():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert [t.name for t in load_tools(root / "tools")] == [
        "citation_consistency", "citation_precision", "find_evaluation_cases", "score_summary", "open_evaluation_case", "allowed_score_range",
        "write_html_report", "note", "semantic_judgment", "source_faithfulness"]
    assert list_skills(root / "skills") == ["coherence", "consistency", "fluency", "leak_check", "relevance"]


def test_sandbox_skills_work_from_any_folder(tmp_path, monkeypatch):
    from pathlib import Path

    skills_dir = Path(__file__).resolve().parents[1] / "skills"
    monkeypatch.chdir(tmp_path)  # skills folder is outside the working folder
    cap = skills_capability(skills_dir)
    assert sorted(s.name for s in cap.skills) == ["coherence", "consistency", "fluency", "leak_check", "relevance"]
    assert all(s.description for s in cap.skills)


TOOL_FILE = '''
from agents import function_tool

@function_tool
def word_count(text: str) -> int:
    """Count words."""
    return len(text.split())

helper = 42
'''


def test_tool_file_is_discovered_and_given_to_agent(tmp_path):
    (tmp_path / "word_count.py").write_text(TOOL_FILE)
    (tmp_path / "_private.py").write_text("raise RuntimeError('should be skipped')")
    tools = load_tools(tmp_path)
    assert [t.name for t in tools] == ["word_count"]
    agent = build_agent(AgentOptions(tools_dir=tmp_path, skills_dir=tmp_path, memory=False))
    assert [t.name for t in agent.tools] == ["submit_evaluation", "word_count"]


def test_tools_export_list(tmp_path):
    (tmp_path / "pick.py").write_text(
        TOOL_FILE + "\n@function_tool\ndef hidden(x: str) -> str:\n    '''h'''\n    return x\n"
        "\nTOOLS = [word_count]\n"
    )
    assert [t.name for t in load_tools(tmp_path)] == ["word_count"]


def test_duplicate_tool_names_rejected(tmp_path):
    (tmp_path / "a.py").write_text(TOOL_FILE)
    (tmp_path / "b.py").write_text(TOOL_FILE)
    with pytest.raises(ToolLoadError):
        load_tools(tmp_path)


def test_skills_are_found(tmp_path):
    (tmp_path / "faithfulness-check").mkdir()
    (tmp_path / "faithfulness-check" / "SKILL.md").write_text(
        "---\nname: faithfulness-check\ndescription: Check claims.\n---\nSteps."
    )
    (tmp_path / "not-a-skill").mkdir()
    assert list_skills(tmp_path) == ["faithfulness-check"]
    agent = build_agent(AgentOptions(tools_dir=tmp_path, skills_dir=tmp_path, memory=False))
    assert "Skills" in [type(c).__name__ for c in agent.capabilities]
