"""Tool: a place to write, so a turn that is not real work can still end in a tool call.

The agent must call a tool on every turn. A run ended when the API cut one reply off
(``incomplete``, reason ``max_messages``), and public reports tie that to forced tool
calls when no tool fits what the model wants to do next. This tool always fits.
It is a mitigation: what filled the cut-off reply was never observed.
"""

from __future__ import annotations

from agents import function_tool


@function_tool
def note(text: str) -> str:
    """Write down a plan, a critique of your draft, or a problem none of your other tools can solve.

    Every turn must be a tool call, so call this instead of replying in plain text.
    Nothing is saved: put what the reader needs in the report itself.

    Args:
        text: The note.
    """
    return "Noted. Carry on with your next tool call, and finish with submit_evaluation."
