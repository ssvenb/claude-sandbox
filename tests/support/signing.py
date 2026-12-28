"""An agent that signs in, for the tests of whoever asks for a sign-in."""
import json

import pytest


@pytest.fixture
def signing_agent(tmp_path, monkeypatch):
    """An agent whose `signIn` is `prog login`: it prints its link (in an OSC 8
    hyperlink), then takes the code from stdin, and leaves its login in ~/.a/login.json. `prog` is put in tmp_path; the caller puts it on a PATH."""
    agents = tmp_path / "agents"
    (agents / "a").mkdir(parents=True)
    (agents / "a/agent.json").write_text(json.dumps({"signIn": ["prog", "login"], "userFiles": [{"default": "~/.a", "kind": "directory", "writes": ["login.json"]}]}))
    (agents / "b").mkdir()
    (agents / "b/agent.json").write_text("{}")
    from interfaces.agent.host import agents as agent_interface
    monkeypatch.setattr(agent_interface, "ROOT", agents)  # where the driver interface's catalog finds agents (SEC-28: no AGENT_ROOT)
    prog = tmp_path / "prog"
    prog.write_text("#!/bin/sh\nprintf 'Opening\\nvisit: \\033]8;;https://example.com/x?a=1\\007https://example.com/x?a=1\\033]8;;\\007\\n'\n"
                   "printf 'Paste code here if prompted > '\nread c\n[ \"$c\" = good ] || { echo 'Bad code'; exit 1; }\nmkdir -p ~/.a && echo '{\"token\": \"new\"}' >~/.a/login.json\n")
    prog.chmod(0o755)
    return prog
