"""src/interfaces/driver/host/views.py: the polling service, as a driver asks it: its client, greeted with whose settings
directory it means, and an operation a plugin provides (views.provided). What the service's jobs run is view_jobs.py's
(test_view_jobs.py), and what a driver watches the views with, Watch's (test_views_watch.py)."""
import json
import subprocess
import sys

import pytest

from interfaces.driver.host import views
from support.harness import REPO


def test_connect_is_homes_service_greeted_with_the_settings_directory(sb, services_home, stand_in):
    """POLL-01, POLL-22, SVC-08: the polling service at its address in the environment given, as the driver, greeted with
    that environment's settings and projects directories."""
    service = stand_in("poll", lambda request: {"ok": {"plugins": []}})
    env = {**sb._env({}), **services_home.env, "SANDBOX_SETTINGS_DIR": str(sb.tmp / "settings")}
    assert views.connect(env=env).get("p") == {"plugins": []}
    [proving, greeting] = service.asked("hello")
    assert service.callers == ["driver"] and proving["args"] == {} and greeting["args"] == views.identity(env) == {
        "settings_dir": str(sb.tmp / "settings"), "projects_dir": str(sb.tmp / "settings/projects")}
    assert service.asked("get")[0]["args"] == {"project": "p"}


def test_SVC_83_a_driver_that_loads_the_views_or_a_run_loads_nothing_that_runs_plugin_or_agent_code():
    """No driver and no run's process imports the job commands."""
    code = f"""
import sys
sys.path.insert(0, {str(REPO / "src")!r})
from interfaces.driver.host import agents, pages, run_job, runs, sessions, suggest, views
print(sorted(m for m in sys.modules if m.rpartition(".")[2] in ("jobs", "view_jobs", "run_jobs", "agent_jobs", "stages", "executor")
             and m.startswith("interfaces.driver.")))
"""
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout.strip()) == (0, "[]"), done.stderr


# --- views.provided: an operation the core declares, run as the one enabled provider's action (PLG-58) ---

class Asked(views.Views):
    """The driver interface's client, the polling service stood in for: the view `get` answers (None: its
    catalog not in yet), what `refresh` answers then, and an action's answer; what it was asked."""

    def __init__(self, view, done=None, refreshed=None):
        self.view, self.done, self.refreshed, self.asked = view, done, refreshed, []

    def get(self, project):
        self.asked.append(("get", project))
        return self.view

    def refresh(self, project, plugin=None, source=None):
        self.asked.append(("refresh", project))
        return self.refreshed

    def action(self, project, plugin, name, arg=""):
        self.asked.append(("action", project, plugin, name, json.loads(arg)))
        return self.done


# The forge operations as the github plugin's manifest declares them (PLG-55, PLG-68).
FORGE = {"forge.create-branch": {"takes": {"name": "string"}, "answers": {"created": "boolean", "message": "string"}},
         "forge.merge": {"takes": {"number": "integer", "base": "string"},
                         "answers": {"merge_commit": "string", "message": "string"}}}


def view(**provides):
    return {"plugins": ["a", *provides], "provides": provides, "notes": [],
            "operations": {p: {n: FORGE[n] for n in ops if n in FORGE} for p, ops in provides.items()}}


def test_provided_runs_the_one_providers_action_with_the_argument_and_answers_the_declared_fields():
    """PLG-58: as JSON data; its other fields left out."""
    client = Asked(view(hub=["forge.create-branch", "forge.merge"]),
                   {"done": True, "message": "", "result": {"created": True, "message": "made", "extra": 1}})
    assert client.provided("app", "forge.create-branch", {"name": "lead/x"}) == {"created": True, "message": "made"}
    assert client.asked[-1] == ("action", "app", "hub", "forge.create-branch", {"name": "lead/x"})


def test_provided_waits_for_a_catalog_not_in_yet():
    """POLL-13: what the plugins provide is in the view once its catalog is."""
    client = Asked({"described": False, "notes": ["Not described yet"]},
                   {"done": True, "message": "", "result": {"merge_commit": "abc", "message": "m"}},
                   refreshed=view(hub=["forge.merge"]))
    assert client.provided("app", "forge.merge", {"number": 1, "base": "x"}) == {"merge_commit": "abc", "message": "m"}
    assert [a[0] for a in client.asked] == ["get", "refresh", "action"]


@pytest.mark.parametrize("provides, says", [
    ({}, "No plugin enabled for project 'app' provides forge.merge."),
    ({"hub": ["forge.create-branch"]}, "No plugin enabled for project 'app' provides forge.merge."),
    ({"hub": ["forge.merge"], "lab": ["forge.merge"]}, "more than one plugin enabled for project 'app' provides forge.merge (hub, lab)"),
], ids=["none", "another-operation", "two"])
def test_provided_refuses_none_or_two_providers_running_nothing(provides, says):
    """PLG-59, PLG-60."""
    client = Asked(view(**provides))
    with pytest.raises(views.NotProvided, match=re_escape(says)):
        client.provided("app", "forge.merge", {"number": 1, "base": "x"})
    assert not [a for a in client.asked if a[0] == "action"]


def test_provided_runs_no_operation_no_enabled_plugin_provides():
    """PLG-55, PLG-59: the sandbox declares none itself: one no provider declares is provided by none."""
    client = Asked(view(hub=["forge.merge"]))
    with pytest.raises(views.NoProvider, match="provides forge.delete-repo"):
        client.provided("app", "forge.delete-repo", {})
    assert not [a for a in client.asked if a[0] == "action"]


def test_provided_answers_the_fields_its_providers_manifest_declares_each_of_its_json_type():
    """PLG-61, PLG-68: the declared fields alone, of the declared JSON types; another field's type fails."""
    declared = {"s": "string", "b": "boolean", "n": "number", "i": "integer", "o": "object", "a": "array"}
    good = {"s": "x", "b": False, "n": 1.5, "i": 2, "o": {}, "a": [], "extra": 1}
    client = Asked({**view(kit=["kit.stamp"]), "operations": {"kit": {"kit.stamp": {"takes": {}, "answers": declared}}}},
                   {"done": True, "message": "", "result": good})
    assert client.provided("app", "kit.stamp", {}) == {k: good[k] for k in declared}
    for field, wrong in (("s", 1), ("b", 0), ("n", True), ("i", 1.5), ("i", False), ("o", []), ("a", {})):
        client = Asked({**view(kit=["kit.stamp"]), "operations": {"kit": {"kit.stamp": {"takes": {}, "answers": declared}}}},
                       {"done": True, "message": "", "result": {**good, field: wrong}})
        with pytest.raises(views.ProviderFailed, match=f"Plugin 'kit' failed kit.stamp: its answer has a .* as {field} "):
            client.provided("app", "kit.stamp", {})


@pytest.mark.parametrize("done, says", [
    ({"done": False, "message": "it said no\nbecause", "result": None}, "Plugin 'hub' failed forge.merge: it said no because"),
    ({"done": True, "message": "", "result": None}, "Plugin 'hub' failed forge.merge: it answered NoneType"),
    ({"done": True, "message": "", "result": {"message": "m"}}, "Plugin 'hub' failed forge.merge: its answer lacks merge_commit"),
    ({"done": True, "message": "", "result": {"merge_commit": 42, "message": "m"}}, "has a int as merge_commit"),
    ({"done": True, "message": "", "result": {"merge_commit": "a", "message": True}}, "has a bool as message"),
], ids=["raised", "no-object", "lacks-a-field", "a-field-of-another-type", "a-boolean-as-a-string"])
def test_provided_answers_a_provider_that_failed_or_answered_another_shape_as_failed(done, says):
    """PLG-61, PLG-62: naming the plugin, the operation and the field, in one line."""
    client = Asked(view(hub=["forge.merge"]), done)
    with pytest.raises(views.ProviderFailed, match=re_escape(says)) as e:
        client.provided("app", "forge.merge", {"number": 1, "base": "x"})
    assert "\n" not in str(e.value)


def test_a_created_that_is_no_boolean_is_a_failed_provider():
    """PLG-61: `created` a boolean."""
    client = Asked(view(hub=["forge.create-branch"]), {"done": True, "message": "", "result": {"created": 1, "message": "m"}})
    with pytest.raises(views.ProviderFailed, match="has a int as created"):
        client.provided("app", "forge.create-branch", {"name": "x"})


def re_escape(text):
    import re
    return re.escape(text)
