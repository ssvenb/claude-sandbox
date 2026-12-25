"""REQUIREMENTS.md › Plugins › orchestrator › Orchestrator runs, through run.sh itself in a terminal of
the test's own: a project's run as a role that is an orchestrator for the project's group."""
import json

import pytest
from acceptance.services import settings_of


def orchestrator_role(sb, role="lead", group="test", plugin=False):
    """Project app in `group`; `role` orchestrates that group (ORC-222: `groupSettings.<group>.orchestrates`),
    the orchestrator plugin enabled for it too where `plugin`; coder does not orchestrate it, but has
    the orchestrator plugin enabled for it (which makes no orchestrator, ORC-222)."""
    (settings_of(sb) / "projects").mkdir(exist_ok=True)
    (settings_of(sb) / "projects/app.json").write_text(json.dumps({"group": group}))
    roles = json.loads((settings_of(sb) / "roles.json").read_text() or "{}")
    roles[role] = {"groupSettings": {group: {"orchestrates": True,
                                             **({"plugins": {"orchestrator": {"enabled": True}}} if plugin else {})}}}
    roles["coder"] = {"groupSettings": {group: {"plugins": {"orchestrator": {"enabled": True}}}}}
    (settings_of(sb) / "roles.json").write_text(json.dumps(roles))


@pytest.mark.parametrize("plugin", [False, True], ids=["orchestrates-only", "orchestrates-with-the-plugin"])
def test_ORC_157_a_projects_run_as_an_orchestrator_role_of_its_group_stops_naming_the_groups_run(cli, sb, short_tmp, plugin):
    """ORC-157, ORC-222: `run.sh --project app --role lead`, lead orchestrating app's group test (its
    `orchestrates`, the orchestrator plugin enabled for it or not): an error naming
    `--group test --role lead`, exit status 1, and no container started."""
    orchestrator_role(sb, plugin=plugin)
    t = cli.terminal("--project", "app", "--role", "lead", SANDBOX_DELEGATION_DIR=str(short_tmp / "none"))
    assert t.ended(60) == 1, t.shown
    assert "--group test --role lead" in t.shown
    assert [c for c in cli.docker.calls() if c[0] in ("create", "start")] == []


def test_ORC_157_a_projects_run_as_another_role_of_the_group_is_no_orchestrator_and_starts(cli, sb):
    """ORC-157, ORC-222: coder does not orchestrate the group (only the orchestrator plugin enabled
    for it): its project run starts as any."""
    orchestrator_role(sb)
    t = cli.terminal("--project", "app", "--role", "coder")
    t.until("agent up", within=60)
    assert "--group test --role" not in t.shown


def test_ORC_157_the_refusal_also_names_the_groups_run_on_that_project(cli, sb, short_tmp):
    """ORC-157 (ORC-231): `run.sh --project app --role lead`, lead orchestrating app's group test: the
    error names, besides `--group test --role lead`, the group's run on app's repo
    (`--group test --role lead --project app`); exit status 1, no container started."""
    orchestrator_role(sb)
    t = cli.terminal("--project", "app", "--role", "lead", SANDBOX_DELEGATION_DIR=str(short_tmp / "none"))
    assert t.ended(60) == 1, t.shown
    assert "--group test --role lead --project app" in " ".join(t.shown.split()), t.shown
    assert [c for c in cli.docker.calls() if c[0] in ("create", "start")] == []


def test_INST_143_list_prints_the_project_a_groups_run_was_started_on(cli, sb, short_tmp):
    """INST-143 (ORC-231, ORC-51): `run.sh --group test --role lead --project app`, lead orchestrating
    group test: the group's run starts on app, and `run.sh --list` prints app as its session's project
    (not the group's `@test`)."""
    orchestrator_role(sb)
    t = cli.terminal("--group", "test", "--role", "lead", "--project", "app", "--run-id", "0a1b2c",
                     SANDBOX_DELEGATION_DIR=str(short_tmp / "none"))
    try:
        t.until("agent up", within=60)
    except AssertionError as e:
        raise AssertionError(f"ORC-51, ORC-231: the group's run on app did not start: {e}") from None
    rows = [r for r in cli.listed() if r[2] == "0a1b2c"]
    assert [r[1] for r in rows] == ["app"], rows
