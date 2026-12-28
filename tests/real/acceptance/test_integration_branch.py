"""SECURITY.md › Plugins › orchestrator (ORC-190..ORC-192): what an orchestrator's `create_branch` and `merge_pull_request` do at a forge, the whole way from its
agent's MCP server (drivers/orchestrator's integrating.py) to the github plugin's forge operations (GH-26), with token-auth's github-app minter answering
HOST_TOKEN for the project group's `hostTokens` entry (TOK-56) and GitHub a stand-in (fake_github.py). The rest of them, at a stand-in provider's, is
drivers/orchestrator's test_integration_branch.py's."""
import datetime
import json
import shutil

import pytest
from support.harness import REPO, load

from acceptance.checkout import IGNORE
from acceptance.services import settings_of

FakeGitHub, MAIN_HEAD = (load("tests/real/acceptance/fake_github.py").__dict__[n] for n in ("FakeGitHub", "MAIN_HEAD"))
integrating = load("drivers/orchestrator/tests/acceptance/integrating.py").integrating
HOST_TOKEN = "ghs_hostTokensSecret0123456789"  # what the minter answers for the group's hostTokens entry
PR = 5


@pytest.fixture
def orchestrator(sb, short_tmp, monkeypatch, request):
    """integrating()'s world, with `.github` the stand-in GitHub, `.host_token` and `.main_head`."""
    root = sb.tmp / "plugins"
    shutil.copytree(REPO / "plugins", root, ignore=IGNORE)
    minter = root / "token-auth/github-app/mint.py"
    minter.write_text(f"#!/bin/sh\necho {HOST_TOKEN}\n")
    copy = sb.own_checkout(plugins_dir=root)
    settings = settings_of(sb)
    (settings / "auth.json").write_text(json.dumps({"coder": {"type": "github-app", "appId": "7"}}))
    (settings / "auth.json").chmod(0o600)
    key = settings / "auth-files/coder/privateKey"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text("-----BEGIN RSA PRIVATE KEY-----\nsecret\n")
    key.chmod(0o600)
    gh = FakeGitHub()
    group = {"agent": "claude", "plugins": {"github": {"enabled": True}, "token-auth": {"hostTokens": [{"kind": "github-app", "auth": "coder"}]}}}
    with integrating(sb, short_tmp, monkeypatch, request, copy, group, GITHUB_API_URL=gh.url) as world:
        world.github, world.host_token, world.main_head = gh, HOST_TOKEN, MAIN_HEAD
        yield world
    gh.close()


def merges(o):
    return o.github.asked("PUT", r"/repos/o/app/pulls/\d+/merge")


# --- ORC-190 (SECURITY.md): only into the integration branch --------------------------------------------

@pytest.mark.parametrize("base", ["main", "release/2", "lead/{today}-abc123", "lead/20261210-def456"],
                         ids=["default-branch", "another-branch", "named-for-today", "another-runs"])
def test_ORC_190_a_pull_request_into_any_other_base_is_refused_and_not_merged(orchestrator, base):
    """ORC-190: approved, green, open: but its base is not the orchestrator's integration branch on
    app (the default branch among them, a branch named for today rather than the run's creation
    day, another run's): refused, nothing merged."""
    o = orchestrator
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    o.github.pull(PR, base=base.format(today=today))
    refusal, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert failed, refusal
    assert merges(o) == []


def test_ORC_190_the_integration_branch_is_the_runs_own_record_not_what_a_request_says(orchestrator):
    """ORC-190: a request straight at the service's address naming a base of its own (anything in the
    container may send one) merges nothing into it: whatever it is answered, nothing is merged."""
    o = orchestrator
    o.github.pull(PR, base="main")
    refusal, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert failed, refusal
    for op in ("merge_pull_request", "merge"):
        for extra in ({"base": "main"}, {"integration": "main"}, {"branch": "main"}):
            said = o.container.ask(op, project="app", number=PR, **extra)
            assert "error" in said, f"ORC-190, ORC-159: {op} with {extra}: {said}"
    assert merges(o) == []


# --- ORC-191 (SECURITY.md): no branch but the integration branch, none moved ------------------------

def test_ORC_191_create_and_merge_write_nothing_but_the_integration_branch_and_the_merge(orchestrator):
    """ORC-191: a create, a second create, a merge, a refused merge: GitHub is asked to write the
    integration branch at main's head once, and the one merge; no ref moved, reset or deleted."""
    o = orchestrator
    o.github.pull(PR, base=o.integration)
    o.github.pull(PR + 1, base="main")
    o.agent.tool("create_branch", project="app")
    o.agent.tool("create_branch", project="app")
    o.agent.tool("merge_pull_request", project="app", number=PR)
    o.agent.tool("merge_pull_request", project="app", number=PR + 1)
    writes = [(m, p, b) for m, p, _, b, _ in o.github.writes()]
    assert writes, "nothing written"
    assert writes[0] == ("POST", "/repos/o/app/git/refs", {"ref": f"refs/heads/{o.integration}", "sha": o.main_head}), writes
    assert [(m, p) for m, p, _ in writes[1:]] == [("PUT", f"/repos/o/app/pulls/{PR}/merge")], writes
    assert o.github.branches["main"] == o.main_head


# --- ORC-192 (SECURITY.md): nothing of the token in an answer ------------------------------------------

def test_ORC_192_no_answer_holds_anything_of_the_host_token(orchestrator):
    """ORC-192: created, existed already, merged, merged already, refused, GitHub refusing: the
    hostTokens github-token is in none of the answers the orchestrator gets."""
    o = orchestrator
    o.github.pull(PR, base=o.integration)
    o.github.pull(PR + 1, merged=True, base=o.integration)
    o.github.pull(PR + 2, draft=True, base=o.integration)
    o.github.pull(PR + 3, base=o.integration)
    o.agent.tool("create_branch", project="app")
    o.agent.tool("create_branch", project="app")
    o.agent.tool("merge_pull_request", project="app", number=PR)
    o.agent.tool("merge_pull_request", project="app", number=PR + 1)
    o.agent.tool("merge_pull_request", project="app", number=PR + 2)
    o.github.fail[("PUT", r"/repos/o/app/pulls/\d+/merge")] = (401, "Bad credentials")
    o.agent.tool("merge_pull_request", project="app", number=PR + 3)
    assert len(o.answers) == 6
    assert o.github.requests, "GitHub was asked nothing"
    for answer in o.answers:
        assert o.host_token not in answer and o.host_token[4:20] not in answer, answer
