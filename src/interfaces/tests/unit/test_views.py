"""src/interfaces/driver/host/views.py: the jobs the polling service runs (its catalog of a project,
one source, one action: POLL-04, POLL-10..POLL-12, POLL-21, POLL-25, SEC-30), and its client as the
driver interface starts it (INST-90, INST-91)."""
import json
import os
import subprocess
import sys
import time

import pytest

from interfaces.driver.host import views
from interfaces.plugin.host import plugins


def job(sb, *argv, **env):
    """The job as the service runs it: a process of its own, with sb.env (and `env`)."""
    done = subprocess.run([*views.JOB, *argv], env=sb._env(env), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    [line] = done.stdout.splitlines()
    return json.loads(line)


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
    assert tier["actions"] == ["sweep"] and tier["filters"][0][0] == "tie" and tier["declarations"] == {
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
    said = job(sb, "source", "project", "lister", "pulls", "30", RUN_ID="0a1b2c", TARGET_BRANCH="elsewhere")["ok"]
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
    said = job(sb, "source", "project", "lister", "s", "30", TARGET_BRANCH="elsewhere")["ok"]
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
    assert job(sb, "source", "project", "lister", "s", "30") == {"ok": {
        "lists": [{"title": "Issues", "items": [{"title": "i", "url": "ui", "on_delete": stamped}]}],
        "run_items": [{"title": "pr", "url": "u3", "branch": "b", "on_delete": stamped}],
        "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
        "live": [{"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
        "branches": [{"branch": "main", "date": "2026-12-01"}], "branches_error": "partly",
        "notes": ["first", "second", "Plugin 'lister': source 's': left out what is not its part of the view: junk."]}}


def test_a_sources_status_command_is_its_plugins_unless_it_declares_one(sb, polled):
    """PLG-23, PLG-40: the job's part names the source's status command by its plugin, relative to
    its directory; a plugin that declared one with api.on_status keeps that one, with a note."""
    source = "def s(view):\n    return {'on_status': ['host/notify.py', view.config('.webhook', '')]}\n"
    polled.write("lister", "plugin.py", source + "def register(api):\n    api.source('s', 60, s)\n")
    said = job(sb, "source", "project", "lister", "s", "30")["ok"]
    assert said["on_status"] == {"lister": [f"{plugins.plugin_root()}/lister/host/notify.py", ""]}
    polled.write("lister", "plugin.py", source + "def register(api):\n    api.on_status(['host/declared.py'])\n    api.source('s', 60, s)\n")
    said = job(sb, "source", "project", "lister", "s", "30")["ok"]
    assert "on_status" not in said and said["notes"] == [
        "Plugin 'lister': source 's': returned a status command (on_status), but its plugin declares one with api.on_status: "
        "the declared one stands, the source's is left out."]


def test_a_failing_source_is_an_error_not_a_part(sb, polled):
    """POLL-12: the service keeps the last result, so what failed is the job's error."""
    polled.write("lister", "plugin.py", "def register(api):\n    api.source('pulls', 60, lambda view: 1 / 0)\n")
    assert job(sb, "source", "project", "lister", "pulls", "30") == {"error": "division by zero"}
    assert job(sb, "source", "project", "lister", "nope", "30") == {"error": "Plugin 'lister' has no source 'nope'."}
    assert job(sb, "source", "project", "broken", "pulls", "30")["error"] == "Plugin 'broken': register(api) failed: no App key"


def test_a_source_answering_no_part_of_a_view_is_an_error_not_a_part(sb, polled):
    """POLL-12: a source answering what is no part of a view (42) failed: the service keeps its last result."""
    polled.write("lister", "plugin.py", "def register(api):\n    api.source('pulls', 60, lambda view: 42)\n")
    assert job(sb, "source", "project", "lister", "pulls", "30") == {"error": "returned int, not its part of the view."}


def test_a_source_past_its_timeout_is_killed_with_what_it_started(sb, polled):
    """POLL-11, SEC-30: the job's supervisor holds the call to the timeout it is given, and kills
    what the call started, even what left its session."""
    pid_file = sb.tmp / "escaped"
    polled.write("lister", "plugin.py", f"""
import subprocess, time
def slow(view):
    p = subprocess.Popen(["sleep", "60"], start_new_session=True)
    open("{pid_file}", "w").write(str(p.pid))
    time.sleep(60)
def register(api):
    api.source("pulls", 60, slow, timeout=1)
""")
    began = time.monotonic()
    assert job(sb, "source", "project", "lister", "pulls", "1") == {"error": "timed out after 1 s"}
    assert time.monotonic() - began < 15
    pid = int(pid_file.read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the source's escaped child outlived it")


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
    assert job(sb, "source", "project", "needy", "needs", "30")["ok"]["lists"] == [{"title": "Needy", "items": [{"title": "n", "url": "un"}]}]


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
