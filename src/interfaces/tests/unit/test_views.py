"""src/interfaces/driver/host/views.py: the jobs the polling service runs (its catalog of a project,
one source, one action: POLL-04, POLL-10..POLL-12, POLL-21, POLL-25, SEC-30), and its client as the
driver interface starts it (INST-90, INST-91)."""
import json
import subprocess

import pytest

from interfaces.driver.host import views
from support.plugins import worker_call
from interfaces.plugin.host import plugins


def job(sb, *argv, **env):
    """The job as the service runs it: a process of its own, with sb.env (and `env`)."""
    done = subprocess.run([*views.JOB, *argv], env=sb._env(env), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    [line] = done.stdout.splitlines()
    return json.loads(line)


def call(sb, project, plugin, source, **env):
    """One call of the source's job worker, as the polling service sends it (POLL-10): its answer."""
    return worker_call(sb._env(env), project, plugin, source)


def test_paths_are_the_processs_settings_and_projects_directories_resolved(sb, polled):
    """POLL-22, SET-31: what a client's settings directory is held to (SANDBOX_SETTINGS_DIR, by default
    ~/.config/claude-sandbox), and its projects/, as this environment resolves them; SANDBOX_PROJECTS_DIR
    names nothing."""
    link = sb.tmp / "link"
    link.symlink_to(sb.tmp)
    said = job(sb, "paths", SANDBOX_SETTINGS_DIR=str(link), SANDBOX_PROJECTS_DIR="/not/this")
    assert said == {"ok": {"settings_dir": str(sb.tmp.resolve()), "projects_dir": str(sb.tmp.resolve() / "projects")}}
    assert views.identity({"HOME": str(sb.home), "SANDBOX_PROJECTS_DIR": str(link)}) == {
        "settings_dir": str((sb.home / ".config/claude-sandbox").resolve()),
        "projects_dir": str((sb.home / ".config/claude-sandbox/projects").resolve())}


def test_the_catalog_lists_the_plugins_in_priority_order_with_their_sources_actions_and_files(sb, polled):
    """POLL-04, POLL-13, PLG-17: each plugin.py's registrations; a register that raises is a note,
    the others listed."""
    said = job(sb, "catalog", "project")["ok"]
    assert [p["name"] for p in said["plugins"]] == ["lister", "tier", "broken"]
    lister, tier, broken = said["plugins"]
    assert lister["actions"] == ["close"] and lister["filters"] == []
    assert lister["declarations"]["commands"] == {"lister": {"changes": [f"{plugins.plugin_root()}/lister/host/changes.py", "{arg}"]}}
    assert tier["actions"] == ["sweep"] and tier["filters"][0][0] == "map" and tier["declarations"] == {
        "commands": {}, "servers": {}, "on_status": {}}
    assert broken["notes"] == ["Plugin 'broken': register(api) failed: no App key"]
    assert said["sources"] == [{"plugin": "lister", "name": "pulls", "seconds": 60, "timeout": 30},
                               {"plugin": "tier", "name": "listed", "seconds": 120, "timeout": 30}]
    # The files the configuration was read from (POLL-05), each as it was then.
    assert set(said["files"]) == {str(polled.file), str(sb.tmp / "settings.json"), str(sb.tmp / "groups/test.json")}
    assert said["files"][str(polled.file)][1] == polled.file.stat().st_size
    assert said["checkout"] == f"{sb.home}/.agent-workspaces/*-{{run_id}}" and said["agent"] == "claude"


def test_a_project_not_of_the_projects_directory_has_no_catalog(sb, polled):
    """POLL-25: the job takes a project's name alone, never a path."""
    assert "No project '../etc/passwd'" in job(sb, "catalog", "../etc/passwd")["error"]
    assert "No project 'other'" in job(sb, "catalog", "other")["error"]


def test_a_source_gives_its_part_of_the_view_from_the_services_environment_less_the_sandboxs_settings(sb, polled):
    """PLG-23, POLL-21: a plugin.py's source with the view's context, no run's (RUN_ID) and none of
    the sandbox's settings the service's environment has (TARGET_BRANCH)."""
    said = call(sb, "project", "lister", "pulls", RUN_ID="0a1b2c", TARGET_BRANCH="elsewhere")["ok"]
    assert said["run_items"][0]["on_delete"] == {"action": "close", "arg": "7", "ask": "Close #7?", "plugin": "lister"}
    assert said["notes"] == ["hello", "env: "]


def test_a_jobs_plugin_code_sees_no_sandbox_setting_in_its_process_environment(sb, polled):
    """POLL-21: register(api) and the source, reading os.environ, see the service's own variables
    (LOG) but none of the sandbox's settings it has (TARGET_BRANCH)."""
    polled.write("lister", "plugin.py", """
import os
SEEN = os.environ.get("TARGET_BRANCH")
def s(view):
    return {"notes": [f"{SEEN} {os.environ.get('TARGET_BRANCH')} {bool(os.environ.get('LOG'))}"]}
def register(api):
    api.source("s", 60, s)
""")
    said = call(sb, "project", "lister", "s", TARGET_BRANCH="elsewhere")["ok"]
    assert said["notes"] == ["None None True"]


def test_a_sources_part_is_of_its_shape_its_views_notes_first(sb, polled):
    """PLG-23: sections, run items, session items, live items, branches or why not, notes; each
    on_delete stamped with the plugin; view.note's notes before the source's own."""
    polled.write("lister", "plugin.py", """
def s(view):
    view.note("first")
    close = {"action": "close", "arg": "3", "ask": "Close?"}
    return {"lists": [{"title": "Issues", "items": [{"title": "i", "url": "ui", "on_delete": close}]}],
            "run_items": [{"title": "pr", "url": "u3", "branch": "b", "on_delete": close}],
            "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
            "live": [{"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
            "branches": [{"branch": "main", "date": "2026-12-01"}], "branches_error": "partly",
            "notes": ["second"], "junk": 1}
def register(api):
    api.source("s", 60, s)
""")
    stamped = {"action": "close", "arg": "3", "ask": "Close?", "plugin": "lister"}
    assert call(sb, "project", "lister", "s") == {"ok": {
        "lists": [{"title": "Issues", "items": [{"title": "i", "url": "ui", "on_delete": stamped}]}],
        "run_items": [{"title": "pr", "url": "u3", "branch": "b", "on_delete": stamped}],
        "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
        "live": [{"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
        "branches": [{"branch": "main", "date": "2026-12-01"}], "branches_error": "partly",
        "notes": ["first", "second"], "junk": 1}}  # PLG-23: any other key kept as it was returned


def test_a_sources_status_command_is_its_plugins_unless_it_declares_one(sb, polled):
    """PLG-23, PLG-40: the job's part names the source's status command by its plugin, relative to
    its directory; a plugin that declared one with api.on_status keeps that one, with a note."""
    source = "def s(view):\n    return {'on_status': ['host/notify.py', view.config('.webhook', '')]}\n"
    polled.write("lister", "plugin.py", source + "def register(api):\n    api.source('s', 60, s)\n")
    said = call(sb, "project", "lister", "s")["ok"]
    assert said["on_status"] == {"lister": [f"{plugins.plugin_root()}/lister/host/notify.py", ""]}
    polled.write("lister", "plugin.py", source + "def register(api):\n    api.on_status(['host/declared.py'])\n    api.source('s', 60, s)\n")
    said = call(sb, "project", "lister", "s")["ok"]
    assert "on_status" not in said and said["notes"] == [
        "Plugin 'lister': source 's': returned a status command (on_status), but its plugin declares one with api.on_status: "
        "the declared one stands, the source's is left out."]


def test_a_failing_source_is_an_error_not_a_part(sb, polled):
    """POLL-12: the service keeps the last result, so what failed is the job's error."""
    polled.write("lister", "plugin.py", "def register(api):\n    api.source('pulls', 60, lambda view: 1 / 0)\n")
    assert call(sb, "project", "lister", "pulls") == {"error": "division by zero"}
    assert call(sb, "project", "lister", "nope") == {"error": "Plugin 'lister' has no source 'nope'."}
    assert call(sb, "project", "broken", "pulls")["error"] == "Plugin 'broken': register(api) failed: no App key"


def test_a_source_answering_no_part_of_a_view_is_an_error_not_a_part(sb, polled):
    """POLL-12: a source answering what is no part of a view (42) failed: the service keeps its last result."""
    polled.write("lister", "plugin.py", "def register(api):\n    api.source('pulls', 60, lambda view: 42)\n")
    assert call(sb, "project", "lister", "pulls") == {"error": "returned int, not its part of the view."}


def test_an_action_takes_its_argument_as_data_and_says_what_failed(sb, polled):
    """PLG-27, PLG-28, POLL-25: a plugin.py's action, the argument handed over as it is, never
    read as a flag; one not registered is refused."""
    assert job(sb, "action", "project", "lister", "close", "7") == {"ok": {}}
    assert job(sb, "action", "project", "lister", "close", "--8") == {"error": "no pull request --8"}
    assert job(sb, "action", "project", "lister", "merge", "7") == {"error": "Plugin 'lister' registered no action 'merge'."}
    # What an action returns is its result (GH-26): {} for nothing.
    assert job(sb, "action", "project", "tier", "sweep", "$(touch x); -rf") == {"ok": {"swept": "$(touch x); -rf"}}
    assert job(sb, "action", "project", "tier", "close", "7") == {"error": "Plugin 'tier' registered no action 'close'."}
    assert polled.log.read_text() == "closed 7\nswept $(touch x); -rf\n"


def test_an_unknown_job_is_said(sb, polled):
    assert "no such job" in job(sb, "catalog")["error"]
    done = subprocess.run([*views.JOB[:-1]], env=sb._env({}), capture_output=True, text=True)
    assert done.returncode == 2 and "usage" in done.stderr


def test_connect_reaches_homes_service_greeted_with_the_settings_directory_and_starts_none(sb):
    """POLL-01, POLL-22, SVC-08: HOME's polling service (whatever XDG_STATE_HOME says), greeted with
    this environment's settings and projects directories; its job command the driver interface's."""
    env = {**sb._env({}), "XDG_STATE_HOME": str(sb.tmp / "xdg")}
    v = views.connect(env=env)
    assert v.dir == sb.home / ".local/state/claude-sandbox/poll"
    assert v.job == views.JOB and v.hello == views.identity(env)
    assert views.connect(sb.tmp / "poll").dir == sb.tmp / "poll"


class Worker:
    """`views.py job worker P PLUGIN SOURCE` as the polling service runs it: calls a line on its
    input, answers a line on its output."""

    def __init__(self, sb, *argv, **env):
        self.proc = subprocess.Popen([*views.JOB, "worker", *argv], env=sb._env(env), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def said(self):
        return json.loads(self.proc.stdout.readline())

    def call(self):
        self.proc.stdin.write("{}\n")
        self.proc.stdin.flush()
        return self.said()

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(30)
        err = self.proc.stderr.read()
        self.proc.stdout.close()
        self.proc.stderr.close()
        return err


def test_a_sources_job_worker_loads_its_plugin_once_and_answers_each_call_in_its_own_process(sb, polled):
    """POLL-10, POLL-33: ready once the plugin is loaded; then each call answered, in the worker's
    process, what the plugin prints going to its standard error, never among its answers."""
    polled.write("lister", "plugin.py", """
import os
LOADED = os.getpid()
print("loading")
def s(view):
    print("calling")
    return {"notes": [f"{LOADED} {os.getpid()}"]}
def register(api):
    api.source("s", 60, s)
""")
    w = Worker(sb, "project", "lister", "s")
    assert w.said() == {"ready": True}
    first, second = w.call(), w.call()
    assert first == second and first["ok"]["notes"] == [f"{w.proc.pid} {w.proc.pid}"]
    assert w.close().count("calling") == 2


def test_a_job_worker_says_why_it_cannot_be_and_a_failing_call_is_its_error(sb, polled):
    """POLL-12, POLL-35: a source it has not is its first line (and its end); a call that raises
    or answers no part of a view is that call's error, and the worker answers the next."""
    w = Worker(sb, "project", "lister", "nope")
    assert w.said() == {"error": "Plugin 'lister' has no source 'nope'."}
    w.close()
    polled.write("lister", "plugin.py", """
calls = []
def s(view):
    calls.append(1)
    if len(calls) == 1:
        return 1 / 0
    return 42 if len(calls) == 2 else {"notes": ["fine"]}
def register(api):
    api.source("s", 60, s)
""")
    w = Worker(sb, "project", "lister", "s")
    assert w.said() == {"ready": True}
    assert w.call() == {"error": "division by zero"}
    assert w.call() == {"error": "returned int, not its part of the view."}
    assert w.call()["ok"]["notes"] == ["fine"]
    w.close()


def test_a_job_workers_plugin_code_sees_no_sandbox_setting_and_its_input_is_none_of_the_calls(sb, polled):
    """POLL-21: os.environ without the sandbox's settings (TARGET_BRANCH); what the plugin reads of
    its standard input (or a process it starts does) is nothing, never a call."""
    polled.write("lister", "plugin.py", """
import os, sys
def s(view):
    return {"notes": [f"{os.environ.get('TARGET_BRANCH')} {sys.stdin.read()!r}"]}
def register(api):
    api.source("s", 60, s)
""")
    w = Worker(sb, "project", "lister", "s", TARGET_BRANCH="elsewhere")
    assert w.said() == {"ready": True}
    assert w.call()["ok"]["notes"] == ["None ''"]
    w.close()


def test_an_authentication_that_cannot_be_applied_is_a_note_of_the_project(sb, polled, monkeypatch):
    """#273 review: the view says why a project has no token, and its plugins are still listed."""
    from common.host import Die

    def refuse(env, owners):
        raise Die("No authentication 'lead' in auth.json")
    monkeypatch.setattr(views, "apply_auth", refuse)
    said = views.catalog("project", sb._env({}))
    assert said["notes"] == ["Its authentications: No authentication 'lead' in auth.json"]
    assert [p["name"] for p in said["plugins"]] == ["lister", "tier", "broken"]
    monkeypatch.undo()
    assert views.catalog("project", sb._env({}))["notes"] == []


def test_a_view_plugin_is_loaded_alone_and_one_whose_register_fails_raises(sb, polled):
    """runs.view_plugin, which the jobs use: the plugin asked for loaded alone (its tokens are the
    credentials service's, CRED-13), another's failing register stopping nothing; the one asked for
    failing raises."""
    from common.host import Die
    from interfaces.driver.host import runs
    ctx = views.Context("project", sb._env({}))
    api = runs.view_plugin(ctx.plugin("lister"), ctx.root)
    assert api.name == "lister"
    with pytest.raises(Die, match="Plugin 'broken': register\\(api\\) failed: no App key"):
        runs.view_plugin(ctx.plugin("broken"), ctx.root)


def test_a_views_context_has_no_push_paths_of_the_services_environment(sb, polled):
    """TOK-40, TOK-61: PUSH_PATHS and PUSH_DENIED_PATHS are a run's, never a view's."""
    ctx = views.Context("project", sb._env({"PUSH_PATHS": '["x/**"]', "PUSH_DENIED_PATHS": '["y/**"]'}))
    assert not {"PUSH_PATHS", "PUSH_DENIED_PATHS"} & set(ctx.env)


def test_the_catalog_tells_the_projects_repo_and_a_plugin_left_unset_is_still_viewed(sb, polled):
    """WEB-182 (Resolve's first message to a project group's run takes the project's repo from its
    view): the core's REPO_URL, from the plugin setting that declares it (git-workspace's `repo`, a
    stand-in's here). A view is not a run: a plugin whose requiredEnv is unmet is not validated
    away, its source answers and its part shows (as `run.sh --web`'s did, #277 review)."""
    (polled.root / "cloner").mkdir()
    (polled.root / "cloner/plugin.json").write_text(json.dumps(
        {"enabledBy": "settings", "settings": [{"key": "repo", "env": "REPO_URL", "type": "string"}]}))
    (polled.root / "needy").mkdir()
    (polled.root / "needy/plugin.json").write_text(json.dumps(
        {"priority": 50, "requiredEnv": ["NEEDY_KEY"], "settings": [{"key": "key", "env": "NEEDY_KEY"}]}))
    (polled.root / "needy/plugin.py").write_text(
        "def register(api):\n    api.source('needs', 60, lambda view: {'lists': [{'title': 'Needy', 'items': [{'title': 'n', 'url': 'un'}]}]})\n")
    sb.config({"plugins": {"lister": {"enabled": True}, "needy": {"enabled": True},
                           "cloner": {"repo": "https://github.com/acme/app.git"}}})
    said = job(sb, "catalog", "project")["ok"]
    assert said["repo"] == "https://github.com/acme/app.git"
    assert "needy" in [p["name"] for p in said["plugins"]] and {"plugin": "needy", "name": "needs"} in [
        {k: s[k] for k in ("plugin", "name")} for s in said["sources"]]
    assert call(sb, "project", "needy", "needs")["ok"]["lists"] == [{"title": "Needy", "items": [{"title": "n", "url": "un"}]}]


@pytest.mark.parametrize("bash", ["host.sh", "web.sh"])
def test_a_plugin_with_a_bash_host_side_is_refused_and_none_of_it_runs(sb, polled, bash):
    """PLG-39, PLG-50: the view of a project with such a plugin enabled is refused, naming the file;
    the file is never run."""
    ran = sb.tmp / "ran"
    (polled.root / "tier" / bash).write_text(f"touch '{ran}'\n")
    assert job(sb, "catalog", "project") == {"error": (
        f"Plugin 'tier' has a {bash} (plugins/tier/{bash}), which the sandbox does not run: "
        "a plugin's host side is its plugin.py.")}
    assert not ran.exists()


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
