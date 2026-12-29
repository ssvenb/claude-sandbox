"""Acceptance tests of the example files (examples/spec/REQUIREMENTS.md, "Example files": EXM-01): each is saved in its scope as a driver saves what a user has entered, by asking the services that keep it
(tests/acceptance/entered.py), the real ones of this checkout in a HOME of the test's, which have the driver interface's checks made with the plugins, the agents and the settings that the repository has. So whoever pastes one into its sheet
of the web UI has it taken."""
import json
import os
from types import SimpleNamespace

import pytest

from support.harness import REPO

from acceptance import entered
from acceptance.services import SANDBOX, Daemon, UsersExecutor, stand_in_docker
from acceptance.services_fixtures import made_home

from interfaces.driver.host import catalog, scopes

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
EXAMPLES = REPO / "examples"
WHOLE = ".claude-sandbox.example.json"  # one file with the keys of every scope
FILES = {kind: sorted(p.relative_to(EXAMPLES).as_posix() for p in EXAMPLES.glob(f"{kind}/*.json")) for kind in ("groups", "projects", "roles")}
GOOGLE = {"type": "gcp-service-account", "serviceAccount": "a@p.iam.gserviceaccount.com"}
# An authentication of each name that an example has, complete ones: whoever takes an example enters these first.
AUTHENTICATIONS = {"claude-sandbox": {"type": "github-app", "appId": "1"}, "claude-sandbox-reviewer": {"type": "github-app", "appId": "2"}, "coder": {"type": "github-app", "appId": "3"}, "gcs-reader": GOOGLE, "data": GOOGLE,
                   "cribl": {"type": "oauth2-client", "tokenUrl": "https://x.example/token", "clientId": "c", "clientSecret": "s"}, "azure-openai": {"type": "api-key", "key": "k"}}


def read(name):
    return json.loads((EXAMPLES / name).read_text())


@pytest.fixture(scope="module")
def saving():
    """`.save(what, value)`: the services' answer to a driver that saves it; the authentications and the example settings are saved."""
    homes = made_home()
    home = next(homes)
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    with stand_in_docker() as docker:
        started = [Daemon(home, {**env, **docker}, name=SANDBOX[1], folder=SANDBOX[0]).start(), Daemon(home, env).start(), UsersExecutor(home, env).start()]
        try:
            entered.ok(entered.authentications(home, save="auth", value=AUTHENTICATIONS), "EXM-01: the authentications that the examples name")
            entered.ok(entered.settings(home, save="system", value=read("settings.json")), "EXM-01: settings.json")
            yield SimpleNamespace(save=lambda what, value: entered.settings(home, save=what, value=value))
        finally:
            for one in reversed(started):
                one.stop()
            next(homes, None)


def test_EXM_01_the_example_settings_are_taken_as_this_machine_s(saving):
    entered.ok(saving.save("system", read("settings.json")), "EXM-01: settings.json")


@pytest.mark.parametrize("name", FILES["groups"])
def test_EXM_01_each_example_group_is_taken_as_a_project_group_s(saving, name):
    entered.ok(saving.save(f"group:{name.split('/')[1].removesuffix('.json')}", read(name)), f"EXM-01: {name}")


@pytest.mark.parametrize("name", FILES["projects"])
def test_EXM_01_each_example_project_is_taken_as_a_project_s(saving, name):
    entered.ok(saving.save(f"project:{name.split('/')[1].removesuffix('.json')}", read(name)), f"EXM-01: {name}")


def test_EXM_01_the_example_roles_are_taken_together(saving):
    """EXM-01: one orchestrates the others by their names, so they are saved as one."""
    roles = {}
    for name in FILES["roles"]:
        roles |= read(name)
    assert len(roles) == len(FILES["roles"]) > 1
    entered.ok(saving.save("roles", roles), "EXM-01: the roles")


def test_EXM_01_the_example_of_every_scope_is_taken_each_key_in_its_own(saving):
    parts = scopes.split(read(WHOLE), catalog.owners())
    group = parts["project"]["group"]
    system = {**read("settings.json"), **parts["system"]}
    entered.ok(saving.save("system", {**system, "groups": sorted({group, *read("settings.json")["groups"], *system["groups"]})}), f"EXM-01: {WHOLE}: this machine's")
    entered.ok(saving.save(f"group:{group}", parts["group"]), f"EXM-01: {WHOLE}: the group's")
    entered.ok(saving.save("project:the-example", parts["project"]), f"EXM-01: {WHOLE}: the project's")
    own = scopes.OWN_KEYS["role"]
    role = {**{k: v for k, v in parts["role"].items() if k in own}, "groupSettings": {group: {k: v for k, v in parts["role"].items() if k not in own}}}
    entered.ok(saving.save("roles", {"the-example": role}), f"EXM-01: {WHOLE}: the role's")


@pytest.mark.parametrize("what, name, plugin, wrong", [("group:personal", "groups/personal.json", "git-workspace", {"branchGuard": "maybe"}), ("project:claude-sandbox", "projects/claude-sandbox.json", "dev-server", {"port": "none"})])
def test_EXM_01_an_example_with_a_value_that_its_setting_does_not_take_would_not_be_taken(saving, what, name, plugin, wrong):
    """The check itself: the same file with one setting of a plugin's wrong is refused, naming the setting."""
    config = read(name)
    config["plugins"][plugin] |= wrong
    said = saving.save(what, config)
    assert "ok" not in said and [*wrong][0] in json.dumps(said), f"EXM-01: {said}"
