"""src/interfaces/driver/host/delegation.py: the delegation contract for a driver that serves it, and
what of the configuration it checks requests against."""
import json

from interfaces.driver.host import config, delegation
from services.delegation.host import contract


def test_a_driver_speaks_the_services_contract_through_its_interface():
    assert (delegation.request, delegation.ok, delegation.refusal, delegation.Refused, delegation.opening,
            delegation.ask_service, delegation.root) == (contract.request, contract.ok, contract.refusal, contract.Refused,
                                                         contract.opening, contract.ask_service, contract.root)
    assert not hasattr(delegation, "starter_env")  # what a session starts with is what its run's open handed over


def test_a_groups_projects_are_those_whose_file_names_it(tmp_path):
    projects = tmp_path / "projects"  # of the settings directory (SET-31)
    projects.mkdir()
    for name, own in {"app": {"group": "work"}, "api": {"group": "work"}, "blog": {"group": "home"}, "none": {}}.items():
        (projects / f"{name}.json").write_text(json.dumps(own))
    (projects / "broken.json").write_text("{")
    (projects / "list.json").write_text("[]")
    env = {"SANDBOX_SETTINGS_DIR": str(tmp_path)}
    assert delegation.projects(env, "work") == ["api", "app"]
    assert delegation.projects(env, "home") == ["blog"] and delegation.projects(env, "other") == []
    assert [config.project_group(env, n) for n in ("app", "none", "broken", "list", "missing")] == ["work", "", "", "", ""]


def test_the_roles_are_named_and_described_and_none_without_a_readable_file(tmp_path):
    roles = tmp_path / "roles.json"
    roles.write_text(json.dumps({"coder": {"label": "Coder", "description": "Opens pull requests", "briefing": "x"}, "lead": {}}))
    assert delegation.roles({"SANDBOX_SETTINGS_DIR": str(tmp_path)}) == {
        "coder": {"label": "Coder", "description": "Opens pull requests"}, "lead": {"label": "lead", "description": ""}}
    roles.write_text("[]")
    assert delegation.roles({"SANDBOX_SETTINGS_DIR": str(tmp_path)}) == {}



def test_an_orchestrators_integration_branch_is_its_runs_own_branchs_name(tmp_path):
    """ORC-180 (GW-04): <prefix>/<yyyymmdd>-<RUN_ID>, the prefix the group's branchPrefix, else its
    agent's manifest's, else its agent's name."""
    env = {"SANDBOX_SETTINGS_DIR": str(tmp_path)}
    (tmp_path / "groups").mkdir()
    group = tmp_path / "groups/work.json"
    group.write_text(json.dumps({"plugins": {"git-workspace": {"branchPrefix": "lead"}}}))
    assert delegation.integration_branch(env, "work", "abc123", "20261210") == "lead/20261210-abc123"
    group.write_text(json.dumps({"agent": "copilot"}))
    assert delegation.integration_branch(env, "work", "abc123", "20261210") == "copilot/20261210-abc123"
    # The run's own agent (a resumed run keeps it) over the group's current one.
    assert delegation.integration_branch(env, "work", "abc123", "20261210", "claude") == "claude-code/20261210-abc123"
    group.unlink()  # no group file: claude's
    assert delegation.integration_branch(env, "work", "abc123", "20261210") == "claude-code/20261210-abc123"
