"""A plugin.py's part of the project's view (src/interfaces/plugin/host/api.py): its sources, actions,
tie and map filters and declarations, as register(api) registers them, and a source's or action's
call in a process of its own with the view's context (PLG-23..PLG-28, PLG-32, CFG-14)."""
import json
import os
import textwrap
import time

import pytest

from common.host import Die
from interfaces.plugin.host import api, plugins
from services.credentials.host.tokens import Tokens

NONE = Tokens(without_role=True)  # a view's token interface with no provider in it


@pytest.fixture
def loaded(sb):
    """`loaded(plugin_py)`: plugin "p" with that plugin.py, loaded (its Api)."""
    root = sb.tmp / "plugins"

    def run(source, name="p"):
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "plugin.json").write_text("{}")
        (root / name / "plugin.py").write_text(textwrap.dedent(source))
        [p] = [p for p in plugins.discover(root) if p.name == name]
        return api.load(p, root)
    run.root = root
    return run


def env(**more):
    return {"PATH": os.environ["PATH"], "HOME": "/h", "RUN_ID": "0a1b2c", "RUN_DATE": "20261210", "RESUME": "0",
            "REPO_URL": "https://github.com/o/r", "PROJECT_CONFIG_JSON": json.dumps({"plugins": {"p": {"host": "ghe", "n": [1]}}}),
            **more}


# --- registering -----------------------------------------------------------------------------------

def test_register_keeps_the_sources_actions_filters_and_declarations(loaded):
    a = loaded("""
        def s(view): pass
        def act(view, arg): pass
        def register(api):
            api.source("pulls", 60, s)
            api.source("live", 2.0, s, timeout=120)
            api.action("close-pr", act)
            api.tie(".branch")
            api.map(". + {x: 1}")
            api.tie(".other")
            api.command("changes", ["host/changes.py", "--since", "{arg}"])
            api.command("plain", ["git", "status"])
            api.server(["/abs/vscode.py"])
            api.on_status(["host/notify.py"])
    """)
    assert [(s.name, s.seconds, s.timeout) for s in a.sources.values()] == [("pulls", 60, 30), ("live", 2, 120)]
    assert list(a.actions) == ["close-pr"]
    assert a.filters == [["tie", ".branch"], ["map", ". + {x: 1}"], ["tie", ".other"]]
    d = str(loaded.root / "p")
    assert a.declarations() == {"commands": {"p": {"changes": [f"{d}/host/changes.py", "--since", "{arg}"],
                                                   "plain": ["git", "status"]}},
                                "servers": {"p": ["/abs/vscode.py"]}, "on_status": {"p": [f"{d}/host/notify.py"]}, "poll": 2}


def test_a_plugin_without_sources_or_declarations_declares_nothing(loaded):
    assert loaded("def register(api): pass\n").declarations() == {"commands": {}, "servers": {}, "on_status": {}}


@pytest.mark.parametrize("call, message", [
    ("api.source('pulls', 1, f)", "Plugin 'p': source 'pulls': its interval is 1, not a whole number of seconds from 2 to 3600."),
    ("api.source('pulls', 3601, f)", "source 'pulls': its interval is 3601"),
    ("api.source('pulls', 60.5, f)", "source 'pulls': its interval is 60.5"),
    ("api.source('pulls', True, f)", "source 'pulls': its interval is True"),
    ("api.source('pulls', '60', f)", "source 'pulls': its interval is '60'"),
    ("api.source('pulls', 60, f, timeout=0)", "Plugin 'p': source 'pulls': its timeout is 0, not a whole number of seconds from 1 to 120."),
    ("api.source('pulls', 60, f, timeout=121)", "source 'pulls': its timeout is 121"),
    ("api.source('pulls', 60, f, timeout=1.5)", "source 'pulls': its timeout is 1.5"),
    ("api.source('pulls', 60, 'f')", "Plugin 'p': source 'pulls' takes a function, not 'f'."),
    ("api.source('a b', 60, f)", "Plugin 'p': a source's name is letters, digits, '.', '_' and '-', not 'a b'."),
    ("api.source('x', 60, f); api.source('x', 90, f)", "Plugin 'p': registers the source 'x' twice."),
    ("api.action('close', 3)", "Plugin 'p': action 'close' takes a function, not 3."),
    ("api.action('', f)", "a action's name is"),
    ("api.action('x', f); api.action('x', f)", "Plugin 'p': registers the action 'x' twice."),
    ("api.tie('')", "Plugin 'p': tie takes a jq filter, not ''."),
    ("api.map(None)", "Plugin 'p': map takes a jq filter, not None."),
    ("api.command('c', 'ls -l')", "Plugin 'p': command 'c' takes a command as a list of strings, not 'ls -l'."),
    ("api.command('c', [])", "command 'c' takes a command as a list of strings"),
    ("api.command('c', ['x']); api.command('c', ['y'])", "Plugin 'p': registers the command 'c' twice."),
    ("api.server(['a', 1])", "Plugin 'p': server takes a command as a list of strings"),
    ("api.server(['a']); api.server(['b'])", "Plugin 'p': declares a server twice."),
    ("api.on_status(['a']); api.on_status(['b'])", "Plugin 'p': declares a status command twice."),
])
def test_what_is_registered_wrong_refuses_the_plugin_naming_it(loaded, call, message):
    """PLG-24, PLG-26: an interval or a timeout out of bounds refuses the plugin, naming the source."""
    with pytest.raises(Die) as e:
        loaded(f"def f(*a): pass\ndef register(api):\n    {call}\n")
    assert message in str(e.value)


# --- a source's call ---------------------------------------------------------------------------------

def test_a_source_gives_its_plugins_part_in_web_shs_shape(loaded):
    """PLG-23: sections, run items, session items, live items, branches or why not, notes; each
    on_delete stamped with the plugin, as web.sh's; view.note adds a note."""
    a = loaded("""
        def pulls(view):
            view.note("first")
            close = {"action": "close-pr", "arg": "3", "ask": "Close?"}
            return {"lists": [{"title": "Issues", "items": [{"title": "i", "url": "ui", "on_delete": close}]}],
                    "run_items": [{"title": "pr", "url": "u3", "branch": "b", "on_delete": close}],
                    "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
                    "live": [{"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
                    "branches": [{"branch": "main", "date": "2026-12-01"}], "branches_error": "partly",
                    "notes": ["second"]}
        def register(api):
            api.source("pulls", 60, pulls)
    """)
    part = api.SourceCall(a, "pulls", env(), NONE).part()
    stamped = {"action": "close-pr", "arg": "3", "ask": "Close?", "plugin": "p"}
    assert part == {"lists": [{"title": "Issues", "items": [{"title": "i", "url": "ui", "on_delete": stamped}]}],
                    "run_items": [{"title": "pr", "url": "u3", "branch": "b", "on_delete": stamped}],
                    "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
                    "live": [{"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
                    "branches": [{"branch": "main", "date": "2026-12-01"}], "branches_error": "partly",
                    "notes": ["first", "second"]}


@pytest.mark.parametrize("said, part", [
    # A command of the plugin's own, as api.on_status takes it: relative to its directory.
    (["host/notify.py", "https://h", "generic"], {"on_status": {"p": ["{dir}/host/notify.py", "https://h", "generic"]}}),
    (["/usr/bin/logger", "x"], {"on_status": {"p": ["/usr/bin/logger", "x"]}}),
    (None, {}),
    ([], {"notes": ["Plugin 'p': source 's': left out what is not its part of the view: on_status."]}),
    ("notify.py", {"notes": ["Plugin 'p': source 's': left out what is not its part of the view: on_status."]}),
    (["notify.py", 1], {"notes": ["Plugin 'p': source 's': left out what is not its part of the view: on_status."]}),
])
def test_a_source_may_declare_its_plugins_status_command(loaded, said, part):
    """PLG-23: what depends on the project's configuration, which register(api) never sees
    (agent-status's webhook), as a web.sh's web_on_status did: by the plugin's name, its own alone."""
    a = loaded(f"""
        def s(view):
            return {{"on_status": {said!r}}}
        def register(api):
            api.source("s", 60, s)
    """)
    expected = {"lists": [], "run_items": [], "session_items": [], "live": [], "notes": [], **part}
    if "on_status" in part:
        expected["on_status"] = {"p": [a.replace("{dir}", str(loaded.root / "p")) for a in part["on_status"]["p"]]}
    assert api.SourceCall(a, "s", env(), NONE).part() == expected


def test_a_source_of_a_plugin_that_declares_its_status_command_returns_none(loaded):
    """PLG-40: neither silently wins: the declared one stands, the source's is left out, and a note
    names the plugin and the source."""
    a = loaded("""
        def s(view):
            return {"on_status": ["host/notify.py", "https://h"], "notes": ["kept"]}
        def register(api):
            api.on_status(["host/declared.py"])
            api.source("s", 60, s)
    """)
    part = api.SourceCall(a, "s", env(), NONE).part()
    assert "on_status" not in part
    assert part["notes"] == ["kept", "Plugin 'p': source 's': returned a status command (on_status), but its plugin declares "
                                     "one with api.on_status: the declared one stands, the source's is left out."]
    assert a.declarations()["on_status"] == {"p": [str(loaded.root / "p/host/declared.py")]}


def test_a_sources_view_is_the_projects_without_a_run(loaded, sb):
    """CFG-14: view.config is the plugin's own section, any JSON value; view.env has no RUN_ID."""
    a = loaded("""
        def s(view):
            return {"notes": [json.dumps([view.config(".host"), view.config(".n"), view.config(".none", "dflt"),
                                          view.repo, view.name, str(view.dir), "RUN_ID" in view.env,
                                          "RUN_DATE" in view.env, view.env["PLUGIN_NAME"]])]}
        def register(api):
            api.source("s", 60, s)
    """.replace("def s", "import json\n        def s", 1))
    [said] = api.SourceCall(a, "s", env(), NONE).part()["notes"]
    assert json.loads(said) == ["ghe", [1], "dflt", "https://github.com/o/r", "p", str(loaded.root / "p"), False, False, "p"]


@pytest.mark.parametrize("body, note", [
    ("raise RuntimeError('API down')", "Plugin 'p': source 's': API down"),
    ("raise KeyError('k')", "Plugin 'p': source 's': 'k'"),
    ("return object()", "Plugin 'p': source 's': returned what is not JSON"),
    ("return [1]", "Plugin 'p': source 's': returned list, not its part of the view."),
    ("return {'lists': [{'items': []}], 'run_items': 'x', 'junk': 1, 'notes': ['kept']}",
     "Plugin 'p': source 's': left out what is not its part of the view: junk, lists, run_items."),
    ("view.config('((('); return {}", "Plugin 'p': source 's': plugin_config '(((': jq: "),
    ("import os; os._exit(3)", "Plugin 'p': source 's': ended without an answer"),
])
def test_a_source_that_fails_is_a_note_naming_the_plugin_and_the_source(loaded, body, note):
    a = loaded(f"def s(view):\n    {body}\ndef register(api):\n    api.source('s', 60, s)\n")
    part = api.SourceCall(a, "s", env(), NONE).part()
    assert any(n.startswith(note) for n in part["notes"]), part["notes"]
    assert part["lists"] == [] and part["run_items"] == []


def test_a_source_past_its_timeout_is_killed_with_what_it_started(loaded, sb):
    """PLG-25: its own timeout; what it started (its process group) goes too."""
    pidfile = sb.tmp / "pid"
    a = loaded(f"""
        import subprocess, time
        def s(view):
            p = subprocess.Popen(["sleep", "60"])
            open("{pidfile}", "w").write(str(p.pid))
            time.sleep(60)
        def register(api):
            api.source("s", 60, s, timeout=1)
    """)
    began = time.monotonic()
    assert api.SourceCall(a, "s", env(), NONE).part()["notes"] == ["Plugin 'p': source 's': timed out after 1 s"]
    assert time.monotonic() - began < 10
    pid = int(pidfile.read_text())
    for _ in range(50):
        try:  # gone, or a zombie no one reaped (a container's init may not)
            if open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] == "Z":
                break
        except FileNotFoundError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("what the source started outlived it")


def test_sources_run_at_once_each_in_a_process_of_its_own(loaded):
    a = loaded("""
        import os, time
        def s(view):
            time.sleep(1)
            return {"notes": [str(os.getpid())]}
        def register(api):
            for n in ("a", "b", "c"):
                api.source(n, 60, s)
    """)
    began = time.monotonic()
    calls = [api.SourceCall(a, n, env(), NONE) for n in a.sources]
    pids = [c.part()["notes"][0] for c in calls]
    assert time.monotonic() - began < 2.5 and len(set(pids)) == 3 and str(os.getpid()) not in pids


def test_what_a_source_prints_is_not_its_answer(loaded, capfd):
    a = loaded("def s(view):\n    print('chatter')\n    return {'notes': ['n']}\ndef register(api):\n    api.source('s', 60, s)\n")
    assert api.SourceCall(a, "s", env(), NONE).part()["notes"] == ["n"]
    out = capfd.readouterr()
    assert "chatter" in out.err and "chatter" not in out.out


# --- an action ---------------------------------------------------------------------------------------

def test_an_action_runs_with_the_items_argument_as_data(loaded, sb):
    """PLG-27."""
    done = sb.tmp / "done"
    a = loaded(f"""
        def close(view, arg):
            open("{done}", "w").write(view.name + " " + arg)
        def register(api):
            api.action("close-pr", close)
    """)
    api.call_action(a, "close-pr", env(), "3; rm -rf /", NONE)
    assert done.read_text() == "p 3; rm -rf /"


def test_an_action_that_raises_says_its_message_and_one_not_registered_is_refused(loaded):
    """PLG-28."""
    a = loaded("""
        def close(view, arg):
            raise RuntimeError(f"not a pull request number: {arg}")
        def register(api):
            api.action("close-pr", close)
    """)
    with pytest.raises(Die, match=r"^not a pull request number: x$"):
        api.call_action(a, "close-pr", env(), "x", NONE)
    with pytest.raises(Die, match=r"^Plugin 'p' has no action 'merge'\.$"):
        api.call_action(a, "merge", env(), "x", NONE)


def test_a_call_past_its_timeout_is_killed_then_even_when_collected_later(loaded, sb):
    """PLG-25 (#271 review): the timeout holds whenever its result is collected: a call that ran
    past it is killed at its deadline, and noted, though it would have ended before collection."""
    finished = sb.tmp / "finished"
    a = loaded(f"""
        import time
        def s(view):
            time.sleep(2)
            open("{finished}", "w").write("ran on")
            return {{"notes": ["accepted"]}}
        def register(api):
            api.source("s", 60, s, timeout=1)
    """)
    call = api.SourceCall(a, "s", env(), NONE)
    time.sleep(3.5)  # the bash web.sh run meanwhile
    assert call.part()["notes"] == ["Plugin 'p': source 's': timed out after 1 s"]
    assert not finished.exists()


def test_a_call_that_ended_in_time_counts_however_late_and_large_its_result(loaded):
    """#271 review: judged by when the call ended, its output drained meanwhile, so a result past a
    pipe's buffer is neither blocked nor taken for a timeout."""
    a = loaded("""
        def s(view):
            return {"notes": ["x" * 200_000, "end"]}
        def register(api):
            api.source("s", 60, s, timeout=1)
    """)
    call = api.SourceCall(a, "s", env(), NONE)
    time.sleep(2)
    assert [len(n) for n in call.part()["notes"]] == [200_000, 3]


def _gone(pid):
    """Whether a process is gone, or a zombie no one reaped (a container's init may not)."""
    try:
        return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] == "Z"
    except FileNotFoundError:
        return True


@pytest.mark.parametrize("then, notes", [
    ("return {'notes': ['fast']}", ["fast"]),
    ("time.sleep(30)", ["Plugin 'p': source 's': timed out after 1 s"]),
])
def test_a_child_that_leaves_the_calls_session_neither_holds_the_call_nor_outlives_it(loaded, sb, then, notes):
    """SEC-30 (#271 review 2): a source's child that calls setsid() and never execs (out of the
    call's process group, holding whatever pipes the call had) is killed with the call, and
    neither delays its verdict nor turns an answer in time into a timeout."""
    pidfile = sb.tmp / "escaped"
    a = loaded(f"""
        import os, time
        def s(view):
            if os.fork() == 0:
                os.setsid()
                open("{pidfile}", "w").write(str(os.getpid()))
                time.sleep(20)
                os._exit(0)
            while not os.path.exists("{pidfile}"):
                time.sleep(0.01)
            {then}
        def register(api):
            api.source("s", 60, s, timeout=1)
    """)
    began = time.monotonic()
    assert api.SourceCall(a, "s", env(), NONE).part()["notes"] == notes
    assert time.monotonic() - began < 5
    pid = int(pidfile.read_text())
    for _ in range(30):
        if _gone(pid):
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("the call's escaped child outlived it")


def test_a_supervisor_that_fails_says_why(loaded, monkeypatch):
    """#271 review 2: the note carries why, not only that there was no answer."""
    a = loaded("def s(view):\n    return {}\ndef register(api):\n    api.source('s', 60, s)\n")
    forks = []
    real = os.fork

    def fork():
        forks.append(1)
        if len(forks) == 1:
            return real()  # the supervisor, which then fails to fork the call
        raise OSError(11, "Resource temporarily unavailable")
    monkeypatch.setattr(os, "fork", fork)
    [note] = api.SourceCall(a, "s", env(), NONE).part()["notes"]
    assert note == "Plugin 'p': source 's': its supervisor failed: [Errno 11] Resource temporarily unavailable"


def test_an_answer_in_time_is_drained_however_late_past_the_grace_it_is_collected(loaded, monkeypatch):
    """#271 review 3: the cap on the wait for the verdict counts from when collection starts where
    that is later, so a verdict there already is read in full, past a pipe's buffer too."""
    monkeypatch.setattr(api, "GRACE", 0)
    a = loaded("""
        def s(view):
            return {"notes": ["x" * 200_000, "end"]}
        def register(api):
            api.source("s", 60, s, timeout=1)
    """)
    call = api.SourceCall(a, "s", env(), NONE)
    time.sleep(1.5)  # past its deadline and the grace
    assert [len(n) for n in call.part()["notes"]] == [200_000, 3]


def test_a_supervisor_that_never_answers_is_killed_once_and_the_call_with_it(loaded, sb, monkeypatch):
    """#271 review 3: GRACE past the deadline the supervisor is killed (once, before it is reaped),
    and its call goes with it (PR_SET_PDEATHSIG)."""
    pidfile = sb.tmp / "worker"
    a = loaded(f"""
        import os, time
        def s(view):
            open("{pidfile}", "w").write(str(os.getpid()))
            time.sleep(60)
        def register(api):
            api.source("s", 60, s, timeout=1)
    """)
    here, real_select = os.getpid(), api.select.select

    def select(*args):
        if os.getpid() != here:  # the supervisor: stuck for good
            time.sleep(120)
        return real_select(*args)
    monkeypatch.setattr(api.select, "select", select)
    monkeypatch.setattr(api, "GRACE", 1)
    killed, real_kill = [], api._kill
    monkeypatch.setattr(api, "_kill", lambda pid: killed.append(pid) or real_kill(pid))
    began = time.monotonic()
    call = api.SourceCall(a, "s", env(), NONE)
    assert call.part()["notes"] == ["Plugin 'p': source 's': timed out after 1 s, and its supervisor did not say so"]
    assert time.monotonic() - began < 5 and killed == [call._started[0]]
    worker = int(pidfile.read_text())
    for _ in range(30):
        if _gone(worker):
            break
        time.sleep(0.1)
    else:
        os.kill(worker, 9)
        pytest.fail("the call outlived its supervisor")


@pytest.mark.parametrize("error, note", [
    (KeyboardInterrupt(), "its supervisor failed: KeyboardInterrupt"),
    (OSError(), "its supervisor failed: OSError"),
])
def test_a_supervisor_failure_without_a_message_names_its_kind(loaded, monkeypatch, error, note):
    """#271 review 3: as the worker's are."""
    a = loaded("def s(view):\n    return {}\ndef register(api):\n    api.source('s', 60, s)\n")
    here, real = os.getpid(), os.fork

    def fork():
        if os.getpid() != here:
            raise error
        return real()
    monkeypatch.setattr(os, "fork", fork)
    assert api.SourceCall(a, "s", env(), NONE).part()["notes"] == [f"Plugin 'p': source 's': {note}"]


def test_a_failure_without_a_message_names_its_kind():
    assert (api._why(KeyError()), api._why(KeyboardInterrupt()), api._why(ValueError("v"))) == ("KeyError", "KeyboardInterrupt", "v")


# --- the token interface: the view's -------------------------------------------------------------

def test_a_sources_view_token_is_the_projects_without_a_role_from_an_enabled_provider(loaded, sb):
    """PLG-33, PLG-34: tokens_of hands the providers of the plugins loaded (the enabled ones) the
    project's configuration without a role; a source asks, naming no plugin."""
    provider = loaded("""
        def mint(request):
            return f"{request.type}-{request.which}-{request.without_role}-{request.config('.host')}-{'RUN_ID' in request.env}"
        def register(api):
            api.provide_token("x", mint, answers=("repo", "granted"))
    """, name="token")
    p = loaded("""
        def s(view):
            return {"notes": [view.token("x"), str(view.token("x", "granted")), str(view.token("y"))]}
        def register(api):
            api.source("s", 60, s)
    """, name="p")
    env_ = env(PROJECT_CONFIG_JSON=json.dumps({"plugins": {"token": {"host": "ghe"}}}))
    tokens = api.tokens_of({"token": provider, "p": p}, loaded.root, env_, without_role=True)
    assert api.SourceCall(p, "s", env_, tokens).part()["notes"] == [
        "Plugin 'p': no y token for the project: no plugin enabled for the project without a role provides y tokens",
        "x-repo-True-ghe-False", "x-granted-True-ghe-False", "None"]
    # Not loaded (not enabled): no provider.
    alone = api.tokens_of({"p": p}, loaded.root, env_, without_role=True)
    assert api.SourceCall(p, "s", env_, alone).part()["notes"][0].endswith("provides x tokens")


def test_a_view_token_whose_provider_fails_is_none_with_its_first_line_as_the_note(loaded):
    """PLG-36: the source goes on without; the note says why, the provider's first line."""
    provider = loaded("""
        def register(api):
            api.provide_token("x", lambda request: (_ for _ in ()).throw(RuntimeError("HTTP 401 Bad credentials\\nhint")))
    """, name="token")
    p = loaded("""
        def s(view):
            return {"notes": [str(view.token("x")), str(view.token("x", note=False))]}
        def register(api):
            api.source("s", 60, s)
    """, name="p")
    tokens = api.tokens_of({"token": provider, "p": p}, loaded.root, env(), without_role=True)
    assert api.SourceCall(p, "s", env(), tokens).part()["notes"] == [
        "Plugin 'p': no x token for the project: HTTP 401 Bad credentials", "None", "None"]


def test_an_actions_view_token_is_answered_too(loaded, sb):
    log = sb.tmp / "log"
    provider = loaded('def register(api):\n    api.provide_token("x", lambda request: "tok")\n', name="token")
    p = loaded(f"""
        def act(view, arg):
            open("{log}", "w").write(view.token("x") + " " + arg)
        def register(api):
            api.action("close", act)
    """, name="p")
    api.call_action(p, "close", env(), "7", api.tokens_of({"token": provider, "p": p}, loaded.root, env(), without_role=True))
    assert log.read_text() == "tok 7"


@pytest.mark.parametrize("tokens, error", [
    (None, TypeError), ("tokens", TypeError), (Tokens(without_role=False), ValueError)])
def test_a_view_is_handed_the_token_interface_of_its_configuration_or_refused(loaded, tokens, error):
    """No stand-in: a source or an action without the view's token interface (one without a role)
    would answer "no token" where an enabled provider would give one (#274 review)."""
    a = loaded("def s(view): pass\ndef act(view, arg): pass\ndef register(api):\n    api.source('s', 60, s)\n    api.action('a', act)\n")
    with pytest.raises(error):
        api.SourceCall(a, "s", env(), tokens)
    with pytest.raises(error):
        api.call_action(a, "a", env(), "x", tokens)
    with pytest.raises(error):
        api.view_env(a, env(), tokens)
