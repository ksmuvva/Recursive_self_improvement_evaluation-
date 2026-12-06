import subprocess
import sys
import textwrap

import pytest

from rsi_eval.agent import AgentOptions, build_agent, resolve_mode


@pytest.mark.parametrize(
    "platform, expected",
    [("win32", "local"), ("cygwin", "local"), ("darwin", "sandbox"), ("linux", "sandbox")],
)
def test_auto_picks_by_platform(platform, expected):
    assert resolve_mode("auto", platform) == expected


def test_forced_mode_wins():
    assert resolve_mode("local", "darwin") == "local"
    assert resolve_mode("sandbox", "win32") == "sandbox"


def test_both_modes_build_the_same_agent(tmp_path):
    opts = dict(tools_dir=tmp_path, skills_dir=tmp_path, memory=False)
    local = build_agent(AgentOptions(mode="local", **opts))
    sandbox = build_agent(AgentOptions(mode="sandbox", **opts))
    assert type(local).__name__ == "Agent"
    assert type(sandbox).__name__ == "SandboxAgent"
    for agent in (local, sandbox):
        assert agent.name == "RSIEvaluator"
        assert agent.tools[0].name == "submit_evaluation"
        assert agent.model_settings.tool_choice == "required"
    assert {"list_files", "read_file", "write_file"} <= {t.name for t in local.tools}


def test_local_mode_works_without_unix_only_modules(tmp_path):
    """Simulate Windows: block the Unix-only modules the SDK sandbox needs."""
    script = textwrap.dedent(
        """
        import sys
        for name in ("fcntl", "pty", "termios", "pwd", "grp"):
            sys.modules[name] = None  # any import of these now fails, as on Windows
        from pathlib import Path
        from rsi_eval.agent import AgentOptions, build_agent
        from rsi_eval.runner import run_evaluation
        from rsi_eval.cli import main
        agent = build_agent(AgentOptions(mode="local", memory=False,
                                         tools_dir=Path("x"), skills_dir=Path("x")))
        assert "agents.sandbox.sandboxes.unix_local" not in sys.modules
        print("ok", type(agent).__name__)
        """
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                            cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok Agent"
