"""REQUIREMENTS.md › Plugins › orchestrator › Orchestrator runs, through run.sh itself in a terminal of
the test's own: a project's run as a role that is an orchestrator for the project's group."""
import json

import pytest


def orchestrator_role(sb, role="lead", group="test", plugin=False):
    """Project app in `group`; `role` orchestrates that group (ORC-219: `groupSettings.<group>.orchestrates`),
    the orchestrator plugin enabled for it too where `plugin`; coder does not orchestrate it, but has
    the orchestrator plugin enabled for it (which makes no orchestrator, ORC-219)."""
    (sb.tmp / "projects").mkdir(exist_ok=True)
    (sb.tmp / "projects/app.json").write_text(json.dumps({"group": group}))
    roles = json.loads((sb.tmp / "roles.json").read_text() or "{}")
    roles[role] = {"groupSettings": {group: {"orchestrates": True,
                                             **({"plugins": {"orchestrator": {"enabled": True}}} if plugin else {})}}}
    roles["coder"] = {"groupSettings": {group: {"plugins": {"orchestrator": {"enabled": True}}}}}
    (sb.tmp / "roles.json").write_text(json.dumps(roles))


@pytest.mark.parametrize("plugin", [False, True], ids=["orchestrates-only", "orchestrates-with-the-plugin"])
def test_ORC_157_a_projects_run_as_an_orchestrator_role_of_its_group_stops_naming_the_groups_run(cli, sb, short_tmp, plugin):
    """ORC-157, ORC-219: `run.sh --project app --role lead`, lead orchestrating app's group test (its
    `orchestrates`, the orchestrator plugin enabled for it or not): an error naming
    `--group test --role lead`, exit status 1, and no container started."""
    orchestrator_role(sb, plugin=plugin)
    t = cli.terminal("--project", "app", "--role", "lead", SANDBOX_DELEGATION_DIR=str(short_tmp / "none"))
    assert t.ended(60) == 1, t.shown
    assert "--group test --role lead" in t.shown
    assert [c for c in cli.docker.calls() if c[0] in ("create", "start")] == []


def test_ORC_157_a_projects_run_as_another_role_of_the_group_is_no_orchestrator_and_starts(cli, sb):
    """ORC-157, ORC-219: coder does not orchestrate the group (only the orchestrator plugin enabled
    for it): its project run starts as any."""
    orchestrator_role(sb)
    t = cli.terminal("--project", "app", "--role", "coder")
    t.until("agent up", within=60)
    assert "--group test --role" not in t.shown
