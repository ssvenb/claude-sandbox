"""A plugin.py's part of the project's view (src/interfaces/plugin/host/api.py): its sources, actions,
tie and map filters and declarations, as register(api) registers them; and what the polling
service's jobs (driver/host/views.py, tested in test_views.py) call a source with: the view's
context (view_env), a process of its own (in_process), its part of the view (part) (PLG-23..PLG-28,
PLG-32, CFG-14, SEC-30)."""
import builtins
import json
import os
import subprocess
import textwrap
import time
from pathlib import Path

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
                                "servers": {"p": ["/abs/vscode.py"]}, "on_status": {"p": [f"{d}/host/notify.py"]}}


def test_the_declared_commands_are_resolved_as_a_sources_status_command_is(loaded):
    """api.command, api.server and api.on_status take a tuple as a list; a relative path is the
    plugin's own, an absolute path and a bare command stay as they are (one resolution: part's too)."""
    a = loaded("""
        def register(api):
            api.command("rel", ("host/c.py", "x"))
            api.command("bare", ["git"])
            api.server(("host/s.py",))
            api.on_status(["/abs/n.py"])
    """)
    d = str(loaded.root / "p")
    assert a.declarations() == {"commands": {"p": {"rel": [f"{d}/host/c.py", "x"], "bare": ["git"]}},
                                "servers": {"p": [f"{d}/host/s.py"]}, "on_status": {"p": ["/abs/n.py"]}}


@pytest.mark.parametrize("argv, directory, command", [
    (["host/x.py", "a"], Path("/plugins/p"), ["/plugins/p/host/x.py", "a"]),
    (("host/x.py",), Path("/plugins/p"), ["/plugins/p/host/x.py"]),
    (["host/x.py"], None, ["host/x.py"]),
    (["/abs/x.py"], Path("/plugins/p"), ["/abs/x.py"]),
    (["git", "status"], Path("/plugins/p"), ["git", "status"]),
    ([], Path("/plugins/p"), None),
    ("host/x.py", Path("/plugins/p"), None),
    (b"x", Path("/plugins/p"), None),
    (["x", 1], Path("/plugins/p"), None),
    (None, Path("/plugins/p"), None),
    ({"x": 1}, Path("/plugins/p"), None),
])
def test_a_plugins_command_is_checked_and_resolved_in_one_place(argv, directory, command):
    """What api.command, api.server, api.on_status and a source's on_status share: None for what
    is not a non-empty list of strings, else the command, a relative path the plugin's own."""
    assert api._command(argv, directory) == command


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
    ("api.command('c', b'ls')", "Plugin 'p': command 'c' takes a command as a list of strings, not b'ls'."),
    ("api.command('c', None)", "Plugin 'p': command 'c' takes a command as a list of strings, not None."),
    ("api.server(['a', 1])", "Plugin 'p': server takes a command as a list of strings"),
    ("api.server(())", "Plugin 'p': server takes a command as a list of strings, not ()."),
    ("api.on_status('notify.py')", "Plugin 'p': on_status takes a command as a list of strings, not 'notify.py'."),
    ("api.on_status([])", "Plugin 'p': on_status takes a command as a list of strings, not []."),
    ("api.server(['a']); api.server(['b'])", "Plugin 'p': declares a server twice."),
    ("api.on_status(['a']); api.on_status(['b'])", "Plugin 'p': declares a status command twice."),
])
def test_what_is_registered_wrong_refuses_the_plugin_naming_it(loaded, call, message):
    """PLG-24, PLG-26: an interval or a timeout out of bounds refuses the plugin, naming the source."""
    with pytest.raises(Die) as e:
        loaded(f"def f(*a): pass\ndef register(api):\n    {call}\n")
    assert message in str(e.value)


# --- a source's part of the view -----------------------------------------------------------------

WHO = "Plugin 'p': source 's'"
EMPTY = {"lists": [], "run_items": [], "session_items": [], "live": [], "notes": []}


def test_a_sources_part_is_of_its_shape():
    """PLG-23: sections, run items, session items, live items, branches or why not, notes; each
    on_delete stamped with the plugin."""
    close = {"action": "close-pr", "arg": "3", "ask": "Close?"}
    said = {"lists": [{"title": "Issues", "items": [{"title": "i", "url": "ui", "on_delete": close}]}],
            "run_items": [{"title": "pr", "url": "u3", "branch": "b", "on_delete": close}],
            "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
            "live": [{"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
            "branches": [{"branch": "main", "date": "2026-12-01"}], "branches_error": "partly",
            "notes": ["second"]}
    stamped = {**close, "plugin": "p"}
    assert api.part("p", said, WHO) == {
        "lists": [{"title": "Issues", "items": [{"title": "i", "url": "ui", "on_delete": stamped}]}],
        "run_items": [{"title": "pr", "url": "u3", "branch": "b", "on_delete": stamped}],
        "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
        "live": [{"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
        "branches": [{"branch": "main", "date": "2026-12-01"}], "branches_error": "partly",
        "notes": ["second"]}
    assert api.part("p", None, WHO) == EMPTY


@pytest.mark.parametrize("said, part", [
    # A command of the plugin's own, as api.on_status takes it: relative to its directory.
    (["host/notify.py", "https://h", "generic"], {"on_status": {"p": ["/plugins/p/host/notify.py", "https://h", "generic"]}}),
    (["/usr/bin/logger", "x"], {"on_status": {"p": ["/usr/bin/logger", "x"]}}),
    (["logger", "x"], {"on_status": {"p": ["logger", "x"]}}),
    (("host/notify.py",), {"on_status": {"p": ["/plugins/p/host/notify.py"]}}),
    (None, {}),
    ([], {"notes": [f"{WHO}: left out what is not its part of the view: on_status."]}),
    ("notify.py", {"notes": [f"{WHO}: left out what is not its part of the view: on_status."]}),
    (["notify.py", 1], {"notes": [f"{WHO}: left out what is not its part of the view: on_status."]}),
])
def test_a_source_may_declare_its_plugins_status_command(said, part):
    """PLG-23: what depends on the project's configuration, which register(api) never sees
    (agent-status's webhook): by the plugin's name, its own alone."""
    assert api.part("p", {"on_status": said}, WHO, Path("/plugins/p")) == {**EMPTY, **part}


def test_a_source_of_a_plugin_that_declares_its_status_command_returns_none():
    """PLG-40: neither silently wins: the declared one stands, the source's is left out, and a note
    names the plugin and the source, after the source's own."""
    part = api.part("p", {"on_status": ["host/notify.py", "https://h"], "notes": ["kept"]}, WHO, Path("/plugins/p"), True)
    assert part == {**EMPTY, "notes": ["kept", (f"{WHO}: returned a status command (on_status), but its plugin declares "
                                                "one with api.on_status: the declared one stands, the source's is left out.")]}


@pytest.mark.parametrize("said, notes", [
    ([1], [f"{WHO}: returned list, not its part of the view."]),
    ({"lists": [{"items": []}], "run_items": "x", "junk": 1, "notes": ["kept"]},
     ["kept", f"{WHO}: left out what is not its part of the view: junk, lists, run_items."]),
    ({"branches_error": 1, "notes": [2]}, [f"{WHO}: left out what is not its part of the view: branches_error, notes."]),
])
def test_what_is_not_a_sources_part_is_left_out_with_a_note_naming_the_plugin_and_the_source(said, notes):
    """PLG-23: the rest of the part stands."""
    assert api.part("p", said, WHO) == {**EMPTY, "notes": notes}


# --- a source's view -------------------------------------------------------------------------------

def test_a_sources_view_is_the_projects_without_a_run(loaded):
    """CFG-14: view.config is the plugin's own section, any JSON value; view.env has no RUN_ID;
    view.note adds a note."""
    a = loaded("def register(api): pass\n")
    view = api.view_env(a, env(), NONE)
    assert [view.config(".host"), view.config(".n"), view.config(".none", "dflt"), view.repo, view.name, view.dir,
            "RUN_ID" in view.env, "RUN_DATE" in view.env, view.env["PLUGIN_NAME"]] == [
        "ghe", [1], "dflt", "https://github.com/o/r", "p", loaded.root / "p", False, False, "p"]
    with pytest.raises(Die, match=r"^plugin_config '\(\(\(': jq: "):
        view.config("(((")
    view.note("first")
    assert view.notes == ["first"]


# --- a call in a process of its own (in_process, what each job runs in) ----------------------------

@pytest.mark.parametrize("fn, error", [
    (lambda: (_ for _ in ()).throw(RuntimeError("API down")), "API down"),
    (lambda: {}["k"], "'k'"),
    (lambda: object(), "returned what is not JSON"),
    (lambda: os._exit(3), "ended without an answer"),
])
def test_a_call_that_fails_raises_why(fn, error):
    """PLG-23, POLL-12: what the job says as its error."""
    with pytest.raises(Exception) as e:
        api.in_process(fn, 30)
    assert str(e.value).startswith(error)


def test_a_call_runs_in_a_process_and_process_group_of_its_own():
    here = os.getpid()
    pid, group = api.in_process(lambda: (os.getpid(), os.getpgid(0)), 30)
    assert pid != here and group == pid


def test_what_a_call_prints_is_not_its_answer(capfd):
    assert api.in_process(lambda: print("chatter") or {"notes": ["n"]}, 30) == {"notes": ["n"]}
    out = capfd.readouterr()
    assert "chatter" in out.err and "chatter" not in out.out


def test_a_call_past_its_timeout_is_killed_then_even_when_collected_later(sb):
    """PLG-25 (#271 review): the timeout holds whenever its result is collected: a call that ran
    past it is killed at its deadline, and said, though it would have ended before collection."""
    finished = sb.tmp / "finished"

    def s():
        time.sleep(2)
        finished.write_text("ran on")
        return {"notes": ["accepted"]}
    started = api._start(s, 1)
    time.sleep(3.5)
    with pytest.raises(RuntimeError, match=r"^timed out after 1 s$"):
        api._wait(started)
    assert not finished.exists()


def test_a_call_that_ended_in_time_counts_however_late_and_large_its_result():
    """#271 review: judged by when the call ended, its output drained meanwhile, so a result past a
    pipe's buffer is neither blocked nor taken for a timeout."""
    started = api._start(lambda: {"notes": ["x" * 200_000, "end"]}, 1)
    time.sleep(2)
    assert [len(n) for n in api._wait(started)["notes"]] == [200_000, 3]


def _gone(pid):
    """Whether a process is gone, or a zombie no one reaped (a container's init may not). Reaped
    before the open: no such file; after it, before the read: ESRCH (#338)."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except (FileNotFoundError, ProcessLookupError):
        return True


def test_a_process_reaped_between_gone_opening_its_stat_and_reading_it_is_gone(monkeypatch):
    """#338: /proc/PID/stat opened while the process lives and read once it is reaped fails with
    ESRCH (ProcessLookupError), not FileNotFoundError: that, too, is a process gone."""
    child = subprocess.Popen(["sleep", "60"])
    try:
        assert not _gone(child.pid)

        def opened_then_reaped(path, *args, **kwargs):
            f = builtins.open(path, *args, **kwargs)
            child.kill()
            child.wait()
            return f
        monkeypatch.setitem(globals(), "open", opened_then_reaped)
        assert _gone(child.pid)
    finally:
        child.kill()
        child.wait()


@pytest.mark.parametrize("slow", [False, True])
def test_a_child_that_leaves_the_calls_session_neither_holds_the_call_nor_outlives_it(sb, slow):
    """SEC-30 (#271 review 2): a call's child that calls setsid() and never execs (out of the call's
    process group, holding whatever pipes the call had) is killed with the call, and neither delays
    its verdict nor turns an answer in time into a timeout."""
    pidfile = sb.tmp / "escaped"

    def s():
        if os.fork() == 0:
            os.setsid()
            pidfile.write_text(str(os.getpid()))
            time.sleep(20)
            os._exit(0)
        while not pidfile.exists():
            time.sleep(0.01)
        if slow:
            time.sleep(30)
        return {"notes": ["fast"]}
    began = time.monotonic()
    if slow:
        with pytest.raises(RuntimeError, match=r"^timed out after 1 s$"):
            api.in_process(s, 1)
    else:
        assert api.in_process(s, 1) == {"notes": ["fast"]}
    assert time.monotonic() - began < 5
    pid = int(pidfile.read_text())
    for _ in range(30):
        if _gone(pid):
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("the call's escaped child outlived it")


def test_a_supervisor_that_fails_says_why(monkeypatch):
    """#271 review 2: the error carries why, not only that there was no answer."""
    forks = []
    real = os.fork

    def fork():
        forks.append(1)
        if len(forks) == 1:
            return real()  # the supervisor, which then fails to fork the call
        raise OSError(11, "Resource temporarily unavailable")
    monkeypatch.setattr(os, "fork", fork)
    with pytest.raises(RuntimeError) as e:
        api.in_process(dict, 30)
    assert str(e.value) == "its supervisor failed: [Errno 11] Resource temporarily unavailable"


def test_an_answer_in_time_is_drained_however_late_past_the_grace_it_is_collected(monkeypatch):
    """#271 review 3: the cap on the wait for the verdict counts from when collection starts where
    that is later, so a verdict there already is read in full, past a pipe's buffer too."""
    monkeypatch.setattr(api, "GRACE", 0)
    started = api._start(lambda: {"notes": ["x" * 200_000, "end"]}, 1)
    time.sleep(1.5)  # past its deadline and the grace
    assert [len(n) for n in api._wait(started)["notes"]] == [200_000, 3]


def test_a_supervisor_that_never_answers_is_killed_once_and_the_call_with_it(sb, monkeypatch):
    """#271 review 3: GRACE past the deadline the supervisor is killed (once, before it is reaped),
    and its call goes with it (PR_SET_PDEATHSIG)."""
    pidfile = sb.tmp / "worker"

    def s():
        pidfile.write_text(str(os.getpid()))
        time.sleep(60)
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
    started = api._start(s, 1)
    with pytest.raises(TimeoutError, match=r"^timed out after 1 s, and its supervisor did not say so$"):
        api._wait(started)
    assert time.monotonic() - began < 5 and killed == [started[0]]
    for _ in range(30):
        if pidfile.exists():
            break
        time.sleep(0.1)
    worker = int(pidfile.read_text())
    for _ in range(30):
        if _gone(worker):
            break
        time.sleep(0.1)
    else:
        os.kill(worker, 9)
        pytest.fail("the call outlived its supervisor")


@pytest.mark.parametrize("error, why", [
    (KeyboardInterrupt(), "its supervisor failed: KeyboardInterrupt"),
    (OSError(), "its supervisor failed: OSError"),
])
def test_a_supervisor_failure_without_a_message_names_its_kind(monkeypatch, error, why):
    """#271 review 3: as the worker's are."""
    here, real = os.getpid(), os.fork

    def fork():
        if os.getpid() != here:
            raise error
        return real()
    monkeypatch.setattr(os, "fork", fork)
    with pytest.raises(RuntimeError) as e:
        api.in_process(dict, 30)
    assert str(e.value) == why


def test_a_failure_without_a_message_names_its_kind():
    assert (api._why(KeyError()), api._why(KeyboardInterrupt()), api._why(ValueError("v"))) == ("KeyError", "KeyboardInterrupt", "v")


# --- a call forked from a process with threads (#310): a fork copies the forking thread alone, so a
# lock another thread holds then stays held in the child for good ---------------------------------

SRC = Path(api.__file__).resolve().parents[3]


def _python(script: str) -> str:
    """What `script` prints, run by a Python of its own (one that has imported nothing yet), with
    the core's packages on its path."""
    import subprocess
    import sys
    done = subprocess.run([sys.executable, "-I", "-W", "ignore", "-c", textwrap.dedent(script), str(SRC)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_a_call_answers_though_another_thread_was_importing_what_its_supervisor_needs_at_the_fork():
    """The supervisor's prctl(2) came by importing ctypes in the supervisor: a thread of the caller
    importing ctypes at the fork held its import lock, and the supervisor waited for it forever
    (the call: no answer, killed GRACE after its deadline)."""
    said = _python("""
        import os, sys, threading
        sys.path.insert(0, sys.argv[1])
        from interfaces.plugin.host import api
        assert "ctypes" not in sys.modules
        api.GRACE = 1
        importing, ended = threading.Event(), threading.Event()

        def trace(frame, event, arg):  # stops the import in ctypes' module code, its lock held, for 3 s
            if (event, frame.f_code.co_name) == ("call", "<module>") and not importing.is_set() \
                    and frame.f_code.co_filename.endswith(os.path.join("ctypes", "__init__.py")):
                importing.set()
                ended.wait(3)

        def imports():
            sys.settrace(trace)
            import ctypes
        threading.Thread(target=imports, daemon=True).start()
        assert importing.wait(10)
        try:
            print(api.in_process(lambda: {"notes": ["answered"]}, 2))
        except Exception as e:
            print(repr(e))
        ended.set()
    """)
    assert said == "{'notes': ['answered']}\n"


def test_neither_the_supervisor_nor_the_worker_imports_or_loads_anything():
    """What the supervisor and the worker need is resolved before the fork: neither imports a module
    or opens or looks into a shared library (no import lock, no lock of the dynamic loader's), on
    any way a call goes, but what the call itself does."""
    said = _python("""
        import os, sys, time
        sys.path.insert(0, sys.argv[1])
        from interfaces.plugin.host import api
        here, r, w = os.getpid(), *os.pipe()

        def heard(event, args):
            if os.getpid() != here and (event == "import" or event.startswith("ctypes.dl")):
                os.write(w, f"{event} {args[0]!r}\\n".encode())
        sys.addaudithook(heard)
        for fn, timeout in [(lambda: {"notes": []}, 5), (lambda: {}["k"], 5), (lambda: object(), 5),
                            (lambda: os._exit(3), 5), (lambda: time.sleep(5), 0.5)]:
            try:
                api.in_process(fn, timeout)
            except Exception:
                pass
        os.close(w)
        print(os.read(r, 1 << 16).decode(), end="")
    """)
    assert said == ""


def test_a_call_prints_though_another_thread_was_printing_at_the_fork(monkeypatch, capfd):
    """The worker's sys.stdout was sys.stderr, whose lock a thread of the caller writing to it at the
    fork held: what the call printed waited for it forever (the call: timed out)."""
    import fcntl
    import termios
    import threading
    r, w = os.pipe()  # a stderr no one reads (yet): a write to it blocks, the stream's lock held
    stderr = open(w, "w", buffering=1)  # line buffered, as sys.stderr is
    monkeypatch.setattr("sys.stderr", stderr)
    here, real = os.getpid(), os.fork
    writer = threading.Thread(target=lambda: (stderr.write("x" * (1 << 20)), stderr.flush()), daemon=True)

    def fork():
        if os.getpid() == here:  # the supervisor's: once the writer holds the lock
            writer.start()
            full, deadline = fcntl.fcntl(w, 1032), time.monotonic() + 10  # F_GETPIPE_SZ
            while int.from_bytes(fcntl.ioctl(r, termios.FIONREAD, b"\0" * 4), "little") < full:
                if time.monotonic() > deadline:
                    pytest.fail("the writer never filled the pipe (so never held the stream's lock)")
                time.sleep(0.01)
        return real()
    monkeypatch.setattr(os, "fork", fork)
    try:
        assert api.in_process(lambda: print("chatter") or {"notes": ["n"]}, 5) == {"notes": ["n"]}
    finally:
        drain = threading.Thread(target=lambda: [None for _ in iter(lambda: os.read(r, 1 << 16), b"")], daemon=True)
        drain.start()
        writer.join(10)
        stderr.close()
        drain.join(10)
        os.close(r)
    assert "chatter" in capfd.readouterr().err


@pytest.fixture
def fake_libc(monkeypatch):
    """`fake_libc(libc)`: ctypes.CDLL is `libc` for _prctl() to resolve, which resolves anew. After
    the test the real C library is back and _prctl() resolves it anew too: what a fake resolved is
    never what a later call's supervisor and worker get."""
    import ctypes
    api._prctl.cache_clear()
    yield lambda libc: monkeypatch.setattr(ctypes, "CDLL", libc)
    monkeypatch.undo()
    api._prctl.cache_clear()


def test_prctl_is_the_c_librarys_resolved_once(fake_libc):
    opened, calls = [], []

    class Libc:
        def __init__(self, name):
            assert name is None  # the process's own: the C library it runs on
            opened.append(name)
            self.prctl = lambda *args: calls.append(args)
    fake_libc(Libc)
    prctl = api._prctl()
    prctl(api.PR_SET_CHILD_SUBREAPER, 1)
    assert calls == [(36, 1, 0, 0, 0)]
    assert api._prctl() is prctl and len(opened) == 1  # once a process: what its forks inherit


@pytest.mark.parametrize("missing", [OSError("no C library"), AttributeError("prctl")])
def test_prctl_is_nothing_where_there_is_none(fake_libc, missing):
    def none(name):
        raise missing
    fake_libc(none)
    assert api._prctl()(api.PR_SET_PDEATHSIG, 9) is None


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
    p = loaded("def register(api): pass\n", name="p")
    env_ = env(PROJECT_CONFIG_JSON=json.dumps({"plugins": {"token": {"host": "ghe"}}}))
    view = api.view_env(p, env_, api.tokens_of({"token": provider, "p": p}, loaded.root, env_, without_role=True))
    assert [view.token("x"), view.token("x", "granted"), view.token("y")] == ["x-repo-True-ghe-False", "x-granted-True-ghe-False", None]
    assert view.notes == ["Plugin 'p': no y token for the project: no plugin enabled for the project without a role provides y tokens"]
    # Not loaded (not enabled): no provider.
    alone = api.view_env(p, env_, api.tokens_of({"p": p}, loaded.root, env_, without_role=True))
    assert alone.token("x") is None and alone.notes[0].endswith("provides x tokens")


def test_a_view_token_whose_provider_fails_is_none_with_its_first_line_as_the_note(loaded):
    """PLG-36: the source goes on without; the note says why, the provider's first line."""
    provider = loaded("""
        def register(api):
            api.provide_token("x", lambda request: (_ for _ in ()).throw(RuntimeError("HTTP 401 Bad credentials\\nhint")))
    """, name="token")
    p = loaded("def register(api): pass\n", name="p")
    view = api.view_env(p, env(), api.tokens_of({"token": provider, "p": p}, loaded.root, env(), without_role=True))
    assert [view.token("x"), view.token("x", note=False)] == [None, None]
    assert view.notes == ["Plugin 'p': no x token for the project: HTTP 401 Bad credentials"]


@pytest.mark.parametrize("tokens, error", [
    (None, TypeError), ("tokens", TypeError), (Tokens(without_role=False), ValueError)])
def test_a_view_is_handed_the_token_interface_of_its_configuration_or_refused(loaded, tokens, error):
    """No stand-in: a source or an action without the view's token interface (one without a role)
    would answer "no token" where an enabled provider would give one (#274 review)."""
    a = loaded("def register(api): pass\n")
    with pytest.raises(error):
        api.view_env(a, env(), tokens)
