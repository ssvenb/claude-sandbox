"""src/interfaces/driver/host/delegation.py: the delegation contract for a driver that serves it, and
what of the configuration it checks requests against."""
import json

from interfaces.driver.host import delegation
from services.delegation.host import contract


def test_a_driver_speaks_the_services_contract_through_its_interface():
    assert (delegation.request, delegation.ok, delegation.refusal, delegation.Refused) == (
        contract.request, contract.ok, contract.refusal, contract.Refused)


def test_a_groups_projects_are_those_whose_file_names_it(tmp_path):
    for name, own in {"app": {"group": "work"}, "api": {"group": "work"}, "blog": {"group": "home"}, "none": {}}.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(own))
    (tmp_path / "broken.json").write_text("{")
    (tmp_path / "list.json").write_text("[]")
    env = {"SANDBOX_PROJECTS_DIR": str(tmp_path)}
    assert delegation.projects(env, "work") == ["api", "app"]
    assert delegation.projects(env, "home") == ["blog"] and delegation.projects(env, "other") == []


def test_the_roles_are_named_and_described_and_none_without_a_readable_file(tmp_path):
    roles = tmp_path / "roles.json"
    roles.write_text(json.dumps({"coder": {"label": "Coder", "description": "Opens pull requests", "briefing": "x"}, "lead": {}}))
    assert delegation.roles({"SANDBOX_ROLES_FILE": str(roles)}) == {
        "coder": {"label": "Coder", "description": "Opens pull requests"}, "lead": {"label": "lead", "description": ""}}
    roles.write_text("[]")
    assert delegation.roles({"SANDBOX_ROLES_FILE": str(roles)}) == {}


def test_a_session_the_server_starts_inherits_nothing_of_the_orchestrators_own_run():
    environ = {"HOME": "/h", "PATH": "/bin", "SANDBOX_WEB_BIND": "127.0.0.1", "RUN_ID": "abc123", "SANDBOX_ROLE": "lead",
               "SANDBOX_GROUP": "work", "PROJECT_CONFIG_JSON": "{}", "HOST_CWD": "", "GH_AUTH": "lead", "GH_APP_ID": "7",
               "CLAUDE_EFFORT": "max", "SANDBOX_DELEGATION_SERVER": "[]", "ENABLED_PLUGINS": "orchestrator"}
    assert delegation.starter_env(environ) == {"HOME": "/h", "PATH": "/bin", "SANDBOX_WEB_BIND": "127.0.0.1"}
