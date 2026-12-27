"""migrate-to-stack.py, in this process and as this user: what it takes for an installation of the version before, how it asks that version's sandbox service, what it ends
and removes, and in which order. systemctl and docker are stood in for: nothing here reaches this machine's. The real thing: tests/acceptance/test_migration*.py."""
import importlib.util
import json
import os
import pwd
import socket
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest
from support.harness import REPO

ME = pwd.getpwuid(os.getuid())


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("migrate_to_stack", REPO / "migrate-to-stack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def host(script, tmp_path, monkeypatch):
    """A host of the version before: `.home`, `.units` (its folder), `.broker`, `.system`; `.calls` each systemctl and docker; `.active` the units that run; `.containers`;
    `.scopes` the lines of `list-units`; `.migration()` what checked() finds there."""
    home = Path(os.path.realpath(tmp_path)) / "home"
    monkeypatch.setattr(script, "own_environment", lambda: None, raising=False)  # this process's stays: its own test
    h = types.SimpleNamespace(home=home, units=home / ".config/systemd/user", broker=tmp_path / "lib", system=tmp_path / "system", calls=[], active=set(), containers=[], scopes=[],
                              stuck=set(), environment="", docker=0, on_stop=lambda units: None)
    user = pwd.struct_passwd((ME.pw_name, "x", 4711, ME.pw_gid, "", str(home), "/bin/sh"))
    for folder in (h.units, h.broker, h.system, tmp_path / "run/systemd"):
        folder.mkdir(parents=True)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setattr(script, "BROKER", h.broker)
    monkeypatch.setattr(script, "SYSTEM_UNITS", h.system)
    monkeypatch.setattr(script, "BROKER_SOCKET", tmp_path / "broker.sock")
    monkeypatch.setattr(script, "AGAIN", 0.001)
    monkeypatch.setattr(script.Migration, "as_user", lambda self, fn, *args: fn(*args))  # that it is another process and user: its own test
    monkeypatch.setattr(script.os, "geteuid", lambda: 0)
    monkeypatch.setattr(script, "pwd", types.SimpleNamespace(getpwnam=lambda name: {ME.pw_name: user, "root": pwd.getpwuid(0)}[name], struct_passwd=pwd.struct_passwd))

    def command(*argv):
        h.calls.append(argv)
        out, status = "", 0
        words = [a for a in argv[1:] if not a.startswith("-")]
        if argv[0] == "docker":
            if words[0] == "ps":
                out, status = "\n".join(h.containers), h.docker
            else:
                h.containers = [c for c in h.containers if c in h.stuck]
        elif words[0] == "show-environment":
            out = h.environment
        elif words[0] == "list-units":
            out = "\n".join(h.scopes)
        elif words[0] == "is-active":
            out = "\n".join("active" if u in h.active else "inactive" for u in words[1:])
        elif words[0] in ("stop", "disable"):
            h.active -= set(words[1:]) - h.stuck
            h.scopes = [line for line in h.scopes if line.split()[0] not in words]
            h.on_stop(words[1:])
        return subprocess.CompletedProcess(argv, status, out, "it says why")
    monkeypatch.setattr(script, "command", command)
    for name in script.UNITS:
        (h.units / name).write_text("[Service]\nExecStart=/x\n")
        h.active.add(name)
    (h.units / "default.target.wants").mkdir()
    (h.units / "default.target.wants" / script.SANDBOX).symlink_to(h.units / script.SANDBOX)
    for name in ("broker.py", "sandbox_api.py"):
        (h.broker / name).write_text("#")
    for name in script.BROKER_UNITS:
        (h.system / name).write_text(f"[Service]\nExecStart=/usr/bin/python3 -I /x/broker.py --user {ME.pw_name}\n")
    h.migration = lambda: script.checked(ME.pw_name)
    return h


def did(host, *verbs) -> list:
    """The units each systemctl of these verbs was for."""
    return [[a for a in c[1:] if a.startswith("claude-sandbox-") or a.startswith("run-")] for c in host.calls if c[0] == "systemctl" and set(verbs) & set(c)]


class Service:
    """The sandbox service of before on its socket: `.sessions` by id, one that is stopped over at the next look; `.heard` each request but `hello`; `.line`, where
    it is set, all that it says to any."""

    def __init__(self, home, sessions):
        self.sessions, self.heard, self.line = {s["id"]: s for s in sessions}, [], None
        folder = home / ".local/state/claude-sandbox/sessions"
        folder.mkdir(parents=True, exist_ok=True)
        self.on_stop = lambda s: s.update(exit=0)
        self.server = socket.socket(socket.AF_UNIX)
        at = os.open(folder, os.O_PATH)
        self.server.bind(f"/proc/self/fd/{at}/daemon.sock")
        os.close(at)
        self.server.listen(16)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn, conn.makefile("rwb") as lines:
                for line in lines:
                    lines.write(json.dumps(self.answer(json.loads(line))).encode() + b"\n" if self.line is None else self.line)
                    lines.flush()
                    if self.line is not None:
                        break

    def answer(self, request):
        assert set(request) == {"v", "op", "args"} and request["v"] == 1
        if request["op"] == "hello":
            return {"ok": {}}
        self.heard.append((request["op"], request["args"].get("id")))
        if request["op"] == "list":
            return {"ok": list(self.sessions.values())}
        self.on_stop(self.sessions[request["args"]["id"]])
        return {"ok": {}}


@pytest.fixture
def service(host):
    made = []

    def make(*sessions):
        made.append(Service(host.home, sessions))
        return made[-1]
    yield make
    for s in made:
        s.server.shutdown(socket.SHUT_RDWR)  # its thread is out of accept() by this
        s.server.close()


def session(sid, exit=None, title="a title", **meta):
    return {"id": sid, "exit": exit, "title": title, "meta": meta}


# --- before anything changes ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name, uid, says", [("nobody-of-that-name", 0, "no such user"), ("root", 0, "is root"), (ME.pw_name, 1000, "needs root")])
def test_MIG_05_a_user_it_cannot_move_over_stops_it(script, host, monkeypatch, capsys, name, uid, says):
    monkeypatch.setattr(script.os, "geteuid", lambda: uid)
    assert script.main(["--user", name]) == 1
    assert says in capsys.readouterr().err and host.calls == []


def test_MIG_05_the_broker_of_another_user_stops_it_and_that_user_is_named(script, host, capsys):
    (host.system / script.BROKER_UNITS[1]).write_text("[Service]\nExecStart=/usr/bin/python3 -I /x/broker.py --user otto\n")
    assert script.main(["--user", ME.pw_name]) == 1
    assert "otto's" in capsys.readouterr().err and host.calls == []


def test_a_docker_that_does_not_answer_stops_it_before_anything_changes(script, host, capsys):
    host.docker = 1
    assert script.main(["--user", ME.pw_name]) == 1
    assert "it says why" in capsys.readouterr().err and did(host, "stop") == [] and len(list(host.units.glob("*.*"))) > len(script.UNITS)


@pytest.mark.parametrize("begun", ["stack.py", ".unfinished"], ids=["whole", "cut short"])
def test_MIG_14_a_broker_of_the_stacks_and_units_of_the_drivers_are_nothing_of_the_version_before(script, host, capsys, begun):
    (host.broker / begun).write_text("")
    (host.units / script.SANDBOX).unlink()
    assert script.main(["--user", ME.pw_name]) == 0
    assert "Nothing of the version before" in capsys.readouterr().out and did(host, "stop", "disable") == [] and (host.units / script.WEB).exists()


def test_MIG_02_a_folder_left_empty_by_an_install_host_sh_that_was_cut_short_is_not_the_version_befores(script, host, capsys):
    """Regression: install-host.sh went on with it, and this took it for the version before and removed it."""
    for file in list(host.broker.iterdir()):
        file.unlink()
    (host.units / script.SANDBOX).unlink()
    assert script.main(["--user", ME.pw_name]) == 0
    assert "Nothing of the version before" in capsys.readouterr().out and host.broker.is_dir()


@pytest.mark.parametrize("name", ["broker.py", "sandbox_api.py", "__pycache__"])
def test_MIG_14_a_removal_of_the_broker_that_was_cut_short_leaves_what_tells_it_to_the_last(script, host, monkeypatch, name):
    """Cut short as it comes to each of them in turn."""
    (host.broker / "__pycache__").mkdir()
    m, real, rmtree = host.migration(), Path.unlink, script.shutil.rmtree

    def cut(path, *args, **kw):
        if Path(path).name == name:
            raise KeyboardInterrupt
        return (rmtree if Path(path).is_dir() else real)(path, *args, **kw)
    with monkeypatch.context() as patched:
        patched.setattr(Path, "unlink", cut)
        patched.setattr(script.shutil, "rmtree", cut)
        with pytest.raises(KeyboardInterrupt):
            m.remove_broker()
    assert script.broker_before()
    m.remove_broker()
    assert not host.broker.exists()


# --- the sessions -------------------------------------------------------------------------------------------------------------------------------


def test_MIG_09_every_session_that_runs_is_stopped_once_and_named_by_its_project_group_or_directory(script, host, service):
    s = service(session("a", project="p"), session("b", group="g", title=None), session("c", cwd="/d"), session("d", exit=0))
    done = script.end_all(host.home, 30)
    assert done == {"over": True, "sessions": [{"id": "a", "project": "p", "title": "a title"}, {"id": "b", "project": "@g", "title": ""}, {"id": "c", "project": "/d", "title": "a title"}]}
    assert sorted(sid for op, sid in s.heard if op == "stop") == ["a", "b", "c"]


def test_MIG_09_none_waits_for_another_and_one_that_starts_meanwhile_is_ended_too(script, host, monkeypatch):
    there, both = {"a": session("a"), "b": session("b")}, threading.Barrier(2, timeout=30)

    def ask(home, op, **args):
        if op == "list":
            return [dict(s) for s in list(there.values())]
        if args["id"] in "ab":
            both.wait()  # each stop answers once the other was asked as well
        there.setdefault("late", session("late"))
        there[args["id"]]["exit"] = 0
    monkeypatch.setattr(script, "ask", ask)
    done = script.end_all(host.home, 60)
    assert done["over"] and [x["id"] for x in done["sessions"]] == ["a", "b", "late"]


def test_MIG_09_a_run_that_is_kept_as_open_is_waited_for_and_no_longer_than_that(script, host, service):
    service()
    record = host.home / script.SESSIONS / "runs/r/run.json"
    record.parent.mkdir(parents=True)
    record.write_text("{}")
    assert script.end_all(host.home, 0.05) == {"sessions": [], "over": False}
    record.unlink()
    assert script.end_all(host.home, 30)["over"]


@pytest.mark.parametrize("answer", [b"", b"no json\n", b"[]\n", b'{"error": {"kind": "refused"}}\n'])
def test_MIG_08_a_service_that_answers_in_another_way_is_said_not_to_say_which_sessions_run(script, host, service, capsys, answer):
    service(session("a")).line = answer
    m = host.migration()
    m.say_what_ends()
    m.end_sessions()
    [said] = capsys.readouterr().out.splitlines()
    assert "cannot be told" in said and "/workspace is lost" in said and m.ended == []


def test_a_service_that_is_away_for_a_moment_as_it_is_waited_for_is_asked_again(script, host, monkeypatch):
    """It crashed, say, and systemd starts it again."""
    there, asked = {"a": session("a")}, []

    def ask(home, op, **args):
        if op == "stop":
            there["a"]["exit"] = 0
            return None
        asked.append(op)
        if len(asked) in (2, 3):
            raise script.Stop("it does not answer on its socket")
        return [dict(s) for s in there.values()]
    monkeypatch.setattr(script, "ask", ask)
    assert script.end_all(host.home, 30) == {"over": True, "sessions": [{"id": "a", "project": "", "title": "a title"}]} and len(asked) == 4


# --- what the services had started beside themselves ----------------------------------------------------------------------------------------------


def holder(script, host, quoted=True) -> str:
    """A session holder's command line as systemd describes its scope: a word with a space in quotes, by an older one without."""
    q = '"' if quoted else ""
    return f"{q}/home/x y/.venv/bin/python{q} {q}/home/x y/src/services/sandbox/host/holder.py{q} {host.home}/{script.SESSIONS}/0a --pty 24x80 -- run"


def test_MIG_10_a_holder_is_told_from_whatever_else_names_its_program(script, host):
    program = "/home/me/claude-sandbox/src/services/sandbox/host/holder.py"
    mine = [f"[systemd-run] {holder(script, host)}", holder(script, host, quoted=False), f"/usr/bin/python3 {program} {host.home}/{script.SESSIONS}/0b -- run"]
    others = [f"[systemd-run] /usr/bin/vim {program}", f"/usr/bin/python3 -m pdb {program}", f"/usr/bin/python3 {program} /tmp/sessions/0a", f"/usr/bin/tail -f {program} {host.home}/{script.SESSIONS}/0a/log"]
    host.scopes = [f"run-r{n}.scope loaded active running {line}" for n, line in enumerate([*mine, *others])] + ["init.scope loaded active running System and Service Manager"]
    script.stop_user_units([script.SANDBOX], host.home)
    assert did(host, "stop") == [[script.SANDBOX], ["run-r0.scope", "run-r1.scope", "run-r2.scope"]]


def test_MIG_10_what_a_service_starts_until_it_has_stopped_is_ended_too(script, host):
    """Regression: the scopes were listed first, and one that came after that was left for good."""
    host.on_stop = lambda units: host.scopes.append("claude-sandbox-job-late.scope loaded active running x") if script.SANDBOX in units else None
    script.stop_user_units([script.SANDBOX], host.home)
    assert did(host, "stop") == [[script.SANDBOX], ["claude-sandbox-job-late.scope"]] and host.scopes == []


# --- the whole of it ------------------------------------------------------------------------------------------------------------------------------


def test_MIG_09_MIG_10_MIG_13_it_ends_and_removes_all_in_order_and_says_what_comes_next(script, host, service, capsys):
    service(session("0a", project="app", title="Fix\x1b[2J it\nnow"))
    host.containers = ["c1"]
    host.scopes = ["claude-sandbox-job-1.scope loaded active running x", f"run-r1.scope loaded active running [systemd-run] {holder(script, host)}"]
    dropin = host.units / f"{script.WEB}.d/bind.conf"
    dropin.parent.mkdir()
    dropin.write_text('[Service]\nExecStart=\nExecStart="/a b/serve.sh" --bind my.vpn --insecure-no-login\n')
    launcher, environment, key = host.home / script.LAUNCHER, host.home / script.ENVIRONMENT, host.home / ".local/state/claude-sandbox/service.key"
    launcher.parent.mkdir(parents=True)
    launcher.symlink_to("/another checkout/drivers/web/serve.sh")
    environment.parent.mkdir(parents=True)
    environment.write_text("PATH=/secret\n")
    live = [key, key.with_name("driver.token"), key.with_name("executor.token")]
    for file in live:
        file.write_text("the key")
    assert script.main(["--user", ME.pw_name]) == 0
    said = capsys.readouterr()
    assert [set(units) for units in did(host, "stop")] == [set(script.STARTERS), {*script.SERVICES, script.SANDBOX}, {"claude-sandbox-job-1.scope", "run-r1.scope"}]
    order = [c[0] if c[0] == "docker" else c[2] for c in host.calls if c[:2] == ("docker", "rm") or c[:3] == ("systemctl", "--user", "stop")]
    assert order == ["stop", "docker", "stop", "stop"], "the drivers, the containers, the services, what these had started"
    assert not list(host.units.rglob("claude-sandbox-*")) and not host.broker.exists() and not list(host.system.iterdir())
    assert not launcher.is_symlink() and not environment.exists() and all(file.read_text() == "the key" for file in live)
    lines = said.out.splitlines()
    assert "  This ends 1 running session: what their agents have not pushed from /workspace is lost." in lines and "    0a  app  Fix [2J it now" in lines
    assert "resumed" in said.out and "./install.sh --bind my.vpn" in lines[-1] and "sudo ./install-host.sh --user" in lines[-2]
    assert "secret" not in said.out + said.err and "the key" not in said.out and "service.key" not in said.out and "/.local/state" not in said.out
    host.calls.clear()
    assert script.main(["--user", ME.pw_name]) == 0 and did(host, "stop", "disable") == [], "MIG-14: a second run changes nothing"


def test_MIG_14_a_run_after_one_cut_short_at_any_step_does_the_rest(script, host, monkeypatch):
    """Before each step in turn: until the last is done, the next run finds that there is something to do."""
    for n in range(1, len(script.STEPS)):
        m = host.migration()
        assert m is not None, f"before step {n}"
        for _, step in script.STEPS[:n]:
            step(m)
        assert (host.units / script.SANDBOX).exists()
    assert script.main(["--user", ME.pw_name]) == 0
    assert host.migration() is None and not list(host.units.rglob("claude-sandbox-*")) and not host.broker.exists()


def test_the_failed_state_of_no_unit_but_its_own_is_reset(script, host):
    """Regression: `reset-failed` without a unit is for every unit of the user."""
    for name in script.UNITS:
        (host.units / name).unlink()
    assert script.main(["--user", ME.pw_name]) == 0
    host.calls.clear()
    assert script.remove_user_units(host.home, []) == [] and host.calls == []


@pytest.mark.parametrize("fails", ["remove_containers", "remove_files", "remove_broker"])
def test_MIG_15_a_run_that_stops_names_the_sessions_it_ended_and_the_next_still_finds_the_web_UIs_address(script, host, service, monkeypatch, capsys, fails):
    service(session("0a", project="app"))
    dropin = host.units / f"{script.WEB}.d/bind.conf"
    dropin.parent.mkdir()
    dropin.write_text("[Service]\nExecStart=\nExecStart=/a/serve.sh --bind my.vpn --insecure-no-login\n")

    def stops(self):
        raise script.Stop("why")
    steps = script.STEPS
    monkeypatch.setattr(script, "STEPS", [(title, stops if step.__name__ == fails else step) for title, step in steps])
    assert script.main(["--user", ME.pw_name]) == 1
    said = capsys.readouterr()
    assert "    0a  app  a title" in said.out.splitlines() and "resumed" in said.out and "why" in said.err
    monkeypatch.setattr(script, "STEPS", steps)
    assert script.main(["--user", ME.pw_name]) == 0
    assert "./install.sh --bind my.vpn" in capsys.readouterr().out


def test_MIG_15_one_that_is_cut_short_while_the_sessions_end_names_them(script, host, service, monkeypatch, capsys):
    service(session("0a", project="app"))

    def cut(*_):
        raise KeyboardInterrupt
    monkeypatch.setattr(script, "end_all", cut)
    assert script.main(["--user", ME.pw_name]) == 1
    assert "    0a  app  a title" in capsys.readouterr().out.splitlines()


def test_MIG_13_the_web_UIs_unit_which_has_its_address_goes_with_the_last(script, host):
    m = host.migration()
    for _, step in script.STEPS[:-1]:
        step(m)
    assert {name for name in script.UNITS if (host.units / name).exists()} == {script.WEB, script.SANDBOX}
    script.STEPS[-1][1](m)
    assert m.removed[-2:] == [script.WEB, script.SANDBOX]


def test_a_unit_or_a_container_that_does_not_go_stops_it_and_nothing_is_removed(script, host, monkeypatch, capsys):
    monkeypatch.setattr(script, "GONE", 0.01)
    host.containers, host.stuck = ["c1"], {"c1"}
    assert script.main(["--user", ME.pw_name]) == 1
    assert "c1" in (said := capsys.readouterr().err) and "Run it again" in said
    host.containers, host.stuck, host.active = [], {script.SANDBOX}, {script.SANDBOX}
    assert script.main(["--user", ME.pw_name]) == 1
    assert f"{script.SANDBOX} did not stop" in capsys.readouterr().err
    assert all((host.units / name).exists() for name in script.UNITS) and host.broker.is_dir()


def test_SEC_134_what_a_link_leads_to_stays_and_a_command_that_is_not_install_shs_does_too(script, host, tmp_path):
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "file").write_text("mine")
    (host.units / f"{script.SANDBOX}.d").symlink_to(kept)
    environment, launcher = host.home / script.ENVIRONMENT, host.home / script.LAUNCHER
    environment.parent.mkdir(parents=True)
    environment.symlink_to(kept / "file")
    launcher.parent.mkdir(parents=True)
    launcher.symlink_to(kept / "file")
    script.remove_user_units(host.home, [script.SANDBOX])
    script.remove_files(host.home)
    assert (kept / "file").read_text() == "mine" and launcher.is_symlink() and not environment.is_symlink() and not (host.units / f"{script.SANDBOX}.d").is_symlink()


def test_the_units_are_looked_for_where_the_users_systemd_has_them(script, host, tmp_path):
    host.environment = f"LANG=C\nXDG_CONFIG_HOME={tmp_path}/other\n"
    assert script.units_folder(host.home) == tmp_path / "other/systemd/user" and script.look(host.home)["units"] == []


# --- as root ---------------------------------------------------------------------------------------------------------------------------------------


def test_nothing_of_the_callers_environment_reaches_what_root_runs(tmp_path):
    """Regression: with `su`, which keeps PATH, a `docker` of the user's own ran as root, and DOCKER_HOST led to another Docker."""
    theirs = tmp_path / "docker"
    theirs.write_text("#!/bin/sh\necho theirs\n")
    theirs.chmod(0o755)
    program = f"""import importlib.util, os, shutil
spec = importlib.util.spec_from_file_location("m", {str(REPO / "migrate-to-stack.py")!r})
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
def checked(name):
    print(m.command("env").stdout)
    print("docker:", shutil.which("docker"))
m.checked = checked
m.main(["--user", "x"])
"""
    done = subprocess.run([sys.executable, "-I", "-c", program], env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "DOCKER_HOST": "unix:///theirs", "DOCKER_CONFIG": "/theirs"},
                          capture_output=True, text=True, check=True)
    assert "PATH=" in done.stdout and str(tmp_path) not in done.stdout and "DOCKER_" not in done.stdout, done.stdout
    assert (REPO / "migrate-to-stack.py").read_text().startswith("#!/usr/bin/python3 -I\n")


# --- as NAME ---------------------------------------------------------------------------------------------------------------------------------------


@pytest.fixture
def me(script, monkeypatch):
    """A migration whose steps as NAME run in a process of their own, which stays this user's."""
    monkeypatch.setattr(script.Migration, "become", lambda self: os.chdir("/"))
    return script.Migration(ME)


def test_what_is_done_as_NAME_is_done_in_a_process_of_its_own_whose_answer_or_error_comes_back(script, me):
    pid, at = me.as_user(lambda: [os.getpid(), os.getcwd()])
    assert pid != os.getpid() and at == "/" and os.getcwd() != "/"

    def refuses():
        raise script.Stop("why")
    with pytest.raises(script.Stop, match="^why$"):
        me.as_user(refuses)
    with pytest.raises(script.Stop, match="^ZeroDivisionError: "):
        me.as_user(lambda: 1 / 0)
    with pytest.raises(script.Stop, match="killed"):
        me.as_user(lambda: os.kill(os.getpid(), 9))


def test_what_is_done_as_NAME_ends_with_a_migration_that_is_cut_short(script, me, monkeypatch):
    pids, real = [], os.fork
    monkeypatch.setattr(script.os, "fork", lambda: pids.append(real()) or pids[-1])

    def cut(text):
        raise KeyboardInterrupt
    monkeypatch.setattr(script.json, "loads", cut)
    with pytest.raises(KeyboardInterrupt):
        me.as_user(lambda: None)
    with pytest.raises(ChildProcessError):
        os.waitpid(pids[0], 0)  # it was waited for already
