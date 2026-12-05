"""drivers/web/domain/messages.py: tool calls labelled."""
import pytest
from domain import messages


@pytest.mark.parametrize("given, label", [
    ({"command": "ls -l\nrm x", "description": " "}, "Bash: ls -l"),
    ({"description": "List files", "command": "ls"}, "Bash: List files"),
    ({"file_path": "/a/b"}, "Bash: /a/b"),
    ({"url": "https://x"}, "Bash: https://x"),
    ({"other": "x"}, "Bash"),
    ("not a dict", "Bash"),
    ({"command": "x" * 300}, ("Bash: " + "x" * 300)[:160]),
])
def test_a_tool_call_is_labelled_by_what_it_runs_reads_or_looks_for(given, label):
    assert messages.tool_label("Bash", given) == label
