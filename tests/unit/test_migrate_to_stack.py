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
    volumes = tmp_path / "docker/volumes"
    volumes.mkdir(parents=True)
    owners = {}  # {path: whom it was given to}: this user can give nothing away
    monkeypatch.setattr(script.os, "chown", lambda path, uid, gid, **kw: owners.update({str(path): (uid, gid)}))
    h = types.SimpleNamespace(volume=volumes / "claude-sandbox-4711/_data", owners=owners, home=home, units=home / ".config/systemd/user", broker=tmp_path / "lib", system=tmp_path / "system", calls=[], active=set(), containers=[], scopes=[],
                              stuck=set(), environment="", linger="yes", docker=0, engine="28.0.0", on_stop=lambda units: None)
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
        if argv[0] == "loginctl":
            assert argv == ("loginctl", "show-user", ME.pw_name, "--property=Linger")
            if h.linger is None:
                raise script.Stop("loginctl cannot be run")
            out = f"Linger={h.linger}\n"
        elif argv[0] == "docker":
            if words[0] == "ps":
                out, status = "\n".join(h.containers), h.docker
            elif words[0] == "info":
                out = str(volumes.parent)
            elif words[0] == "version":
                out, status = (h.engine or "") + "\n", int(h.engine is None)
            elif words[0] == "volume":
                if words[1] == "create":
                    assert argv == ("docker", "volume", "create", "--label", "claude-sandbox.owner=4711", "claude-sandbox-4711")
                    h.volume.mkdir(parents=True, exist_ok=True)
                out = str(h.volume) if words[1] == "inspect" else "\n".join(p.name for p in volumes.iterdir())
            else:
                h.containers = [c for c in h.containers if c in h.stuck]
        elif words[0] == "show-environment":
            out = h.environment
        elif words[0] == "list-units":
            out = "\n".join(h.scopes)
        elif words[0] == "is-active":
            out = "\n".join("active" if u in h.active else "inactive" for u in words[1:])
        elif words[0] == "start":
            h.active |= set(words[1:]) - h.stuck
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


@pytest.mark.parametrize("engine, enough", [("20.10.24", False), ("27.5.1", False), ("9.0", False), ("dev", False), ("28.0.0", True), ("28.0.0-rc.1", True), ("100.1", True)])
def test_MIG_20_a_docker_engine_that_the_new_version_cannot_be_installed_on_stops_it_before_anything_changes(script, host, capsys, engine, enough):
    """Regression: install-host.sh and install.sh refuse one older than 28.0 (INST-146, STK-15), and the version before was gone by then."""
    host.engine = engine
    before = sorted(host.units.iterdir()), sorted(host.broker.iterdir()), set(host.active)
    assert script.main(["--user", ME.pw_name]) == (0 if enough else 1)
    said = capsys.readouterr()
    assert (f"Docker Engine {engine} is too old" in said.err and "28.0 or later" in said.err) != enough
    if not enough:
        assert (sorted(host.units.iterdir()), sorted(host.broker.iterdir()), host.active) == before
        assert not said.out and not did(host, "stop", "disable", "start") and not [c for c in host.calls if c[0] == "docker" and c[1] not in ("ps", "version")]


@pytest.mark.parametrize("engine, why", [("", "it says nothing"), (None, "it says why")], ids=["none", "it fails"])
def test_MIG_20_a_docker_that_gives_no_version_stops_it_too_and_that_is_said(script, host, monkeypatch, capsys, engine, why):
    host.engine = engine
    as_it_is = script.command
    monkeypatch.setattr(script, "command", lambda *argv: subprocess.CompletedProcess(argv, 0, "\n", "") if argv[1] == "version" and engine == "" else as_it_is(*argv))
    assert script.main(["--user", ME.pw_name]) == 1
    said = capsys.readouterr().err
    assert f"Docker Engine gives no version ({why})" in said and "28.0 or later" in said and "Engine  is" not in said and not did(host, "stop", "disable", "start")


def test_MIG_14_where_nothing_is_to_be_moved_over_no_docker_engine_is_too_old(script, host, capsys):
    host.engine = "20.10.24"
    for name in script.UNITS:
        (host.units / name).unlink()
    (host.broker / "broker.py").unlink()
    assert script.main(["--user", ME.pw_name]) == 0 and "nothing was changed" in capsys.readouterr().out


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
    keys = [key, key.with_name("driver.token"), key.with_name("executor.token")]
    for file in keys:
        file.write_text("of-the-key")
    assert script.main(["--user", ME.pw_name]) == 0
    said = capsys.readouterr()
    assert [set(units) for units in did(host, "stop")] == [set(script.STARTERS), {*script.SERVICES, script.SANDBOX}, {"claude-sandbox-job-1.scope", "run-r1.scope"}]
    order = [c[0] if c[0] == "docker" else c[2] for c in host.calls if c[:2] == ("docker", "rm") or c[:3] == ("systemctl", "--user", "stop")]
    assert order == ["stop", "docker", "stop", "stop"], "the drivers, the containers, the services, what these had started"
    assert not list(host.units.rglob("claude-sandbox-*")) and not host.broker.exists() and not list(host.system.iterdir())
    assert not launcher.is_symlink() and not any(file.exists() for file in (environment, *keys)) and all(f"    {file}" in said.out.splitlines() for file in keys)
    lines = said.out.partition("\n▸ What you had entered")[0].splitlines()
    assert "  This ends 1 running session: what their agents have not pushed from /workspace is lost." in lines and "    0a  app  Fix [2J it now" in lines
    assert "resumed" in said.out and "./install.sh --bind my.vpn" in lines[-1] and f"sudo loginctl disable-linger {ME.pw_name}" in "".join(lines[:-2]) and "sudo ./install-host.sh --user" in lines[-2]
    assert "secret" not in said.out + said.err and "of-the-key" not in said.out + said.err
    host.calls.clear()
    assert script.main(["--user", ME.pw_name]) == 0 and did(host, "stop", "disable") == [], "MIG-14: a second run changes nothing"


@pytest.mark.parametrize("linger", ["no", None])
def test_MIG_15_nothing_is_said_of_lingering_where_it_is_not_on(script, host, capsys, linger):
    host.linger = linger
    assert script.main(["--user", ME.pw_name]) == 0
    assert "linger" not in "".join(capsys.readouterr())


def test_MIG_13_a_key_that_cannot_be_removed_stops_it_with_the_sandbox_services_unit_there(script, host, capsys):
    """install.sh refuses until the next run has done the rest."""
    key = put(host.home / STATE / "service.key", "the key")
    key.parent.chmod(0o500)
    try:
        assert script.main(["--user", ME.pw_name]) == 1
    finally:
        key.parent.chmod(0o700)
    assert str(key) in capsys.readouterr().err and (host.units / script.SANDBOX).exists() and key.exists()
    assert script.main(["--user", ME.pw_name]) == 0 and not key.exists() and not (host.units / script.SANDBOX).exists()


def test_MIG_14_a_run_after_one_cut_short_at_any_step_does_the_rest(script, host, monkeypatch):
    """Before each step in turn: until the last is done, the next run finds that there is something to do."""
    for n in range(1, len(script.STEPS)):
        m = host.migration()
        assert m is not None, f"before step {n}"
        for _, step in script.STEPS[:n]:
            step(m)
        assert (host.units / script.SANDBOX).exists() is (n < len(script.STEPS) - 1) and (host.volume / script.MARK).exists() is host.volume.exists()
        if n < len(script.STEPS) - 1 and host.volume.exists():
            (host.volume / "state/of-a-run-cut-short").mkdir(parents=True)
    assert host.migration() is None and not (host.volume / script.MARK).exists(), "all that a run cut short before its last step left"
    assert not list(host.units.rglob("claude-sandbox-*")) and not host.broker.exists() and not (host.volume / "state/of-a-run-cut-short").exists()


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
    for _, step in script.STEPS[:-2]:
        step(m)
    assert {name for name in script.UNITS if (host.units / name).exists()} == {script.WEB, script.SANDBOX}
    script.STEPS[-2][1](m)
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
    key = host.home / STATE / "service.key"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.symlink_to(kept / "file")
    launcher.parent.mkdir(parents=True)
    launcher.symlink_to(kept / "file")
    script.remove_user_units(host.home, [script.SANDBOX])
    script.remove_files(host.home)
    assert (kept / "file").read_text() == "mine" and launcher.is_symlink() and not environment.is_symlink() and not key.is_symlink() and not (host.units / f"{script.SANDBOX}.d").is_symlink()


def test_the_units_are_looked_for_where_the_users_systemd_has_them(script, host, tmp_path):
    host.environment = f"LANG=C\nXDG_CONFIG_HOME={tmp_path}/other\n"
    assert script.units_folder(host.home) == tmp_path / "other/systemd/user" and script.look(host.home)["units"] == []


# --- the copy (MIG-06, MIG-07, MIG-11, MIG-12) ------------------------------------------------------------------------------------------------------


STATE, DATA = ".local/state/claude-sandbox", ".local/share/claude-sandbox"
NOW = 1_600_000_000_000_000_123


def put(at: Path, text="x", mode=0o600) -> Path:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text)
    at.chmod(mode)
    return at


def through(script, m, until="copy") -> None:
    for _, step in script.STEPS:
        step(m)
        if step.__name__ == until:
            return


def test_MIG_11_SEC_135_what_the_sandbox_kept_is_in_the_volume_and_what_the_stack_makes_itself_is_not(script, host, service, monkeypatch, capsys):
    service()  # its socket lies in the sessions' directory
    monkeypatch.setattr(script, "WITHIN", 0.05)  # a run is open still
    state, data = host.home / STATE, host.home / DATA
    kept = {"sessions/0a/out": "state/sessions/0a/out", "runs/0a1b2c.json": "state/runs/0a1b2c.json", "agent/homes/claude/0a1b2c/run.json": "state/agent/homes/claude/0a1b2c/run.json",
            "agent/runs/r/home.json": "state/agent/runs/r/home.json", "plugin-data/plugins/p/k": "state/plugin-data/plugins/p/k", "plugin-data/runs/r/entries/p/run.json": "state/plugin-data/runs/r/entries/p/run.json",
            "agent/homes/claude/0a1b2c/.run.json.1": "state/agent/homes/claude/0a1b2c/.run.json.1"}
    for at in kept:
        put(state / at, at)
    put(data / "data/proj/by hand", "mine")
    for at in ("service.key", "driver.token", "credentials/runs/r/credentials/token", "sessions/runs/r/run.json", "agent/runs/r/run.json", "plugin-data/runs/r/run.json", "agent/runs/r/.run.json.140213", "plugin-data/runs/r/.run.json.140213", "credproxy/x", "delegation/x", "poll/x"):
        put(state / at, "a secret")
    put(data / "vscode/x", "a secret"), put(host.home / ".agent-workspaces/w/x", "a secret"), put(host.home / script.ENVIRONMENT, "a secret")
    through(script, host.migration())
    found = {str(p.relative_to(host.volume)): p.read_text() for p in host.volume.rglob("*") if p.is_file()}
    assert found == {**{to: at for at, to in kept.items()}, "data/data/proj/by hand": "mine", script.MARK: str(host.home / script.SETTINGS)} and "a secret" not in capsys.readouterr().out
    for part in ("state", "data", "state/agent"):
        assert (host.volume / part).stat().st_mode & 0o777 == 0o700 and host.owners[str(host.volume / part)] == (4711, ME.pw_gid)
    assert host.volume.stat().st_mode & 0o777 == 0o700


def test_MIG_11_each_is_as_it_was_with_its_mode_and_times_and_links_as_links(script, host, tmp_path):
    copy = host.home / STATE / "agent/homes/claude/0a1b2c"
    put(copy / "program", "#!/bin/sh\n", 0o4755), put(copy / "a\nb '$(id)", "odd", 0o400), put(copy / "empty", "")
    os.link(copy / "program", copy / "the same")
    put(tmp_path / "of somebody", "never read")
    (copy / "out").symlink_to(tmp_path / "of somebody"), (copy / "round").symlink_to("round"), (copy / "folder").symlink_to(tmp_path)
    (copy / "sub/none").mkdir(parents=True)
    os.close(os.open(os.fsencode(copy) + b"/\xff", os.O_CREAT | os.O_WRONLY))
    os.mkfifo(copy / "pipe", 0o640)
    with socket.socket(socket.AF_UNIX) as s:
        at = os.open(copy, os.O_PATH)
        s.bind(f"/proc/self/fd/{at}/socket")
        os.close(at)
    with open(copy / "sparse", "wb") as f:
        f.seek(64 << 20)
        f.write(b"the end")
        f.truncate(80 << 20)
    (copy / "sub").chmod(0o750)
    things = sorted(copy.rglob("*"), reverse=True)
    for n, path in enumerate([*things, copy, copy.parent, copy.parents[1]]):
        os.utime(path, ns=(NOW + n, NOW + n), follow_symlinks=False)

    def listed(top: Path) -> dict:
        def its(p):
            st = p.lstat()
            holds = os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
            return st.st_mode, st.st_mtime_ns, st.st_nlink if p.is_file() else 0, holds
        return {str(p.relative_to(top)): its(p) for p in (top, *top.rglob("*"))}
    before = listed(copy.parents[1])
    m = host.migration()
    through(script, m)
    assert listed(host.volume / "state/agent/homes") == before == listed(copy.parents[1])
    there = host.volume / "state/agent/homes/claude/0a1b2c"
    assert (there / "program").samefile(there / "the same") and (there / "sparse").stat().st_blocks * 512 < 1 << 20
    assert host.owners[str(there / "out")] == (os.getuid(), os.getgid())
    assert m.kept == m.counted((f"{STATE}/agent/homes", None)), "a file of two names and a hole take no more room"


def test_MIG_11_a_prompt_that_waited_as_its_session_ended_is_not_delivered_and_one_of_a_session_that_ran_is_the_services(script, tmp_path):
    """WEB-333: it was kept as `queued`, which the page would show as waiting for ever."""
    waits, had = {"type": "user", "id": "u2", "text": "never had", "queued": True}, {"type": "user", "id": "u1", "text": "had"}
    kept = {"exit": 0, "events": [had, waits, {"type": "exit", "code": 0}], "waiting": [[waits, {"type": "prompt", "text": "never had"}]]}
    now = json.loads(script.as_now("0a/state.json", json.dumps(kept).encode()))
    late = {"type": "user", "id": "u2", "text": "never had", "undelivered": True}
    assert now == {**kept, "events": [had, late, {"type": "exit", "code": 0}], "waiting": [[late, {"type": "prompt", "text": "never had"}]]}
    for same in ({**kept, "exit": None}, {"exit": 0, "events": [had]}, {"exit": 0, "waiting": 7}, []):
        data = json.dumps(same).encode()
        assert script.as_now("0a/state.json", data) == data
    assert script.as_now("0a/meta.json", b"no JSON") == b"no JSON" and script.as_now("0a/out", b"{}") == b"{}"


def test_MIG_11_the_new_sandbox_service_takes_back_a_session_of_whichever_age(script, host, monkeypatch):
    """One the web UI's server had kept itself, one of before there were locks, and one with a prompt that waited."""
    from services.sandbox.host import sessions
    folder = host.home / STATE / "sessions"
    put(folder / "0a/meta.json", json.dumps({"id": "0a", "project": "/p", "kind": "run", "role": "coder", "branch": "b", "run_id": "0a1b2c", "started": 5}))
    put(folder / "0b/meta.json", json.dumps({"id": "0b", "ui": "terminal", "run_id": "0b1b2c", "key": "/p/0b1b2c", "started": 6, "meta": {"project": "/p"}}))
    waits = {"type": "user", "id": "u1", "text": "never had", "queued": True}
    for sid, events in (("0a", [waits]), ("0b", [])):
        put(folder / sid / "state.json", json.dumps({"exit": 0, "events": events, "waiting": [[e, {"type": "prompt", "text": e["text"]}] for e in events], "sent": len(events)}))
        put(folder / sid / "exit", "0")
    through(script, host.migration())
    home = host.volume.parent / "home"  # as a service's container has it
    (home / ".local/state").mkdir(parents=True)
    os.rename(host.volume / "state", home / ".local/state/claude-sandbox")
    monkeypatch.setattr(os, "geteuid", os.getuid)
    back = sessions.Sessions(home / ".local/state/claude-sandbox/sessions", home=home)
    back.restore()
    first, second = (back.sessions[sid] for sid in ("0a", "0b"))
    assert (first.ui, first.key, first.meta, first.locks, first.exit) == ("chat", "/p/0a1b2c", {"project": "/p", "kind": "run", "role": "coder", "branch": "b"}, {}, 0)
    assert (second.ui, second.key, second.locks) == ("terminal", "/p/0b1b2c", {})
    assert [("queued" in e, e.get("undelivered")) for e in first.events if e["type"] == "user"] == [(False, True)]


@pytest.mark.parametrize("place", [".local/share", STATE, f"{STATE}/sessions", f"{DATA}/data"])
def test_SEC_134_a_link_on_the_way_stops_it_before_anything_changes_and_what_it_leads_to_is_not_read(script, host, tmp_path, capsys, place):
    put(host.home / STATE / "runs/r.json"), put(tmp_path / "elsewhere/claude-sandbox/data/x", "of somebody")
    there = host.home / place
    if there.exists():
        there.rename(tmp_path / "aside")
    there.parent.mkdir(parents=True, exist_ok=True)
    there.symlink_to(tmp_path / "elsewhere")
    assert script.main(["--user", ME.pw_name]) == 1
    assert f"{there} is a symbolic link" in capsys.readouterr().err and did(host, "stop") == [] and not host.volume.exists()


@pytest.mark.parametrize("to", ["elsewhere/proj", "nowhere"])
def test_MIG_11_SEC_134_a_projects_data_that_is_a_link_stops_it_before_anything_changes_and_is_named(script, host, tmp_path, capsys, to):
    """Copied as a link it would leave what it leads to behind, and nobody would be told."""
    put(tmp_path / "elsewhere/proj/x", "of the project"), put(host.home / DATA / "data/another/x")
    there = host.home / DATA / "data/proj"
    there.symlink_to(tmp_path / to)
    assert script.main(["--user", ME.pw_name]) == 1
    assert f"{there} is a symbolic link" in capsys.readouterr().err and did(host, "stop") == [] and not host.volume.exists()
    there.unlink()
    (host.home / DATA / "data/another/link").symlink_to(tmp_path / to)  # what a project itself has in there stays one
    assert script.main(["--user", ME.pw_name]) == 0 and os.readlink(host.volume / "data/data/another/link") == str(tmp_path / to)


def test_SEC_134_what_is_replaced_as_it_is_copied_is_not_read(script, host, tmp_path, monkeypatch):
    """NAME, or what runs as NAME, puts another file or a link in its place between the look at it and its opening."""
    secret, at = put(tmp_path / "secret", "of roots"), put(host.home / STATE / "runs/r.json")
    real = os.stat
    for another in (lambda: os.link(secret, at), lambda: at.symlink_to(secret)):
        def swapped(path, *args, another=another, **kw):
            its = real(path, *args, **kw)
            if path == "r.json" and kw.get("dir_fd") is not None:
                at.unlink()
                another()
            return its
        fd = script.opened(host.home, f"{STATE}/runs")
        (tmp_path / "to").mkdir(exist_ok=True)
        with monkeypatch.context() as patched:
            patched.setattr(script.os, "stat", swapped)
            with pytest.raises((script.Stop, OSError)):
                script.Copy().add(fd, str(tmp_path / "to"))
        os.close(fd)
        assert not list((tmp_path / "to").iterdir())


FORGED = "x\n  Now, in the checkout: sudo rm -rf ~\x1b[8m"


@pytest.mark.parametrize("what", ["a device", "one replaced", "one that cannot be copied", "a project's link"])
def test_the_name_of_a_file_that_an_agent_made_puts_nothing_of_its_own_on_roots_terminal(script, host, monkeypatch, capsys, what):
    """An agent that is root in its container chooses it: a line of its own there could name a command for the user to run with sudo."""
    at = host.home / DATA / "data" / ("" if what == "a project's link" else "proj") / FORGED
    at.parent.mkdir(parents=True, exist_ok=True)
    real = os.stat
    if what == "a project's link":
        at.symlink_to("/nowhere")
    else:
        put(at)

    def its(path, *args, **kw):
        found = real(path, *args, **kw)
        if path != FORGED or what not in ("a device", "one replaced"):
            return found
        changed = list(found)
        changed[0 if what == "a device" else 1] = 0o020600 if what == "a device" else 7  # its mode, or its inode
        return types.SimpleNamespace(st_mode=changed[0], st_ino=changed[1], st_dev=found.st_dev, st_nlink=1, st_blocks=0, st_size=0) if what == "a device" else os.stat_result(changed, {"st_blocks": found.st_blocks})
    monkeypatch.setattr(script.os, "stat", its)
    if what == "one that cannot be copied":
        def full(self, fd, to, *args):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(script.Copy, "file", full)
    assert script.main(["--user", ME.pw_name]) == (0 if what == "a device" else 1)
    for sig in script.SIGNALS:
        script.signal.signal(sig, script.signal.SIG_DFL if sig != script.signal.SIGINT else script.signal.default_int_handler)
    said = capsys.readouterr()
    assert "sudo rm -rf ~" in said.err and "\x1b" not in said.err + said.out, "it is named, on one line"
    assert not [line for line in (said.err + said.out).splitlines() if line.strip().startswith("Now, in the checkout: sudo rm")]


def test_MIG_07_a_file_that_a_service_replaces_as_the_room_is_looked_at_stops_nothing(script, host, monkeypatch):
    """The services of before run then, and write their files by a rename."""
    at, real = put(host.home / STATE / "runs/r.json"), os.stat

    def replaced(path, *args, **kw):
        its = real(path, *args, **kw)
        if path == "r.json":
            os.replace(put(at.with_name("new")), at)
        return its
    monkeypatch.setattr(script.os, "stat", replaced)
    assert host.migration().kept > 0


def test_MIG_06_a_volume_that_holds_something_stops_it_naming_the_command_that_removes_it(script, host, capsys):
    put(host.volume / "state/runs/of-the-stack.json")
    assert script.main(["--user", ME.pw_name]) == 1
    assert "sudo docker volume rm claude-sandbox-4711" in capsys.readouterr().err and did(host, "stop") == [] and (host.volume / "state/runs/of-the-stack.json").exists()


def test_MIG_07_too_little_room_stops_it_naming_both_sizes_and_what_an_unfinished_run_left_there_is_room(script, host, monkeypatch, capsys):
    put(host.home / DATA / "data/p/f", "x" * 5_000_000)
    asked = []
    monkeypatch.setattr(script.os, "statvfs", lambda path: asked.append(str(path)) or types.SimpleNamespace(f_bavail=750, f_frsize=4000))
    assert script.main(["--user", ME.pw_name]) == 1
    said = capsys.readouterr().err
    assert "takes 5.0 MB" in said and "only 3.0 MB are free" in said and did(host, "stop") == [] and not host.volume.exists() and asked == [str(host.volume.parents[1])]
    put(host.volume / script.MARK), put(host.volume / "data/data/p/f", "x" * 4_000_000)
    through(script, host.migration())
    assert (host.volume / "data/data/p/f").stat().st_size == 5_000_000


@pytest.mark.parametrize("fails", ["the disk is full", "a signal", "a mistake of its own"])
def test_MIG_12_a_copy_that_fails_leaves_the_version_before_running_and_the_next_run_makes_it_good(script, host, service, monkeypatch, capsys, fails):
    service(session("0a", project="app"))
    put(host.home / STATE / "runs/r.json"), put(host.home / DATA / "data/p/f", "mine")
    ran = {name for name in script.UNITS if name != "claude-sandbox-orchestrator.service"}
    host.active = set(ran)  # that one somebody had stopped
    real = script.Copy.file

    def file(self, fd, to, *args):
        if to.endswith("/p/f"):
            raise {"the disk is full": OSError(28, "No space left on device"), "a signal": KeyboardInterrupt(), "a mistake of its own": TypeError("x")}[fails]
        return real(self, fd, to, *args)
    with monkeypatch.context() as patched:
        patched.setattr(script.Copy, "file", file)
        assert script.main(["--user", ME.pw_name]) == 1
    said = capsys.readouterr()
    assert {"the disk is full": "p/f could not be copied: No space left on device", "a signal": "cut short", "a mistake of its own": "TypeError: x"}[fails] in said.err
    assert "The version before runs on, without the sessions that were ended" in said.err and "    0a  app  a title" in said.out.splitlines()
    assert host.active == ran and all((host.units / name).exists() for name in script.UNITS) and (host.broker / "broker.py").exists() and did(host, "disable") == []
    assert [p.name for p in host.volume.iterdir()] == [script.MARK], "what was copied does not fill the disk on which the version before runs"
    for sig in script.SIGNALS:
        script.signal.signal(sig, script.signal.SIG_DFL if sig != script.signal.SIGINT else script.signal.default_int_handler)
    assert script.main(["--user", ME.pw_name]) == 0
    assert (host.volume / "data/data/p/f").read_text() == "mine" and not (host.volume / script.MARK).exists() and not host.broker.exists()


def test_MIG_12_what_was_copied_goes_before_the_old_units_start_again(script, host, monkeypatch):
    """It may have filled the disk that they write on."""
    m = host.migration()
    put(host.volume / script.MARK), put(host.volume / "state/runs/r.json")
    there = []
    monkeypatch.setattr(script, "start_user_units", lambda names: there.extend(p.name for p in host.volume.iterdir()) or [])
    m.put_back()
    for sig in script.SIGNALS:
        script.signal.signal(sig, script.signal.SIG_DFL if sig != script.signal.SIGINT else script.signal.default_int_handler)
    assert there == [script.MARK]


def test_MIG_12_a_unit_that_does_not_start_again_is_named(script, host, monkeypatch, capsys):
    m = host.migration()
    host.active, host.stuck = set(), {script.WEB}
    said = m.put_back()
    for sig in script.SIGNALS:
        script.signal.signal(sig, script.signal.SIG_DFL if sig != script.signal.SIGINT else script.signal.default_int_handler)
    assert said == f"Of the version before {script.WEB} did not start again: see journalctl --user" and script.SANDBOX in host.active
    m.ran = []
    assert "Nothing of the version before ran" in m.put_back()


def test_MIG_13_with_the_broker_alone_nothing_is_copied_and_it_says_so_and_names_no_command_that_removes_what_was_kept(script, host, capsys):
    for name in script.UNITS:
        (host.units / name).unlink()
    host.active = set()
    put(host.home / STATE / "runs/r.json"), put(host.home / DATA / "data/p/f", "mine")
    assert script.main(["--user", ME.pw_name]) == 0
    said = capsys.readouterr().out
    assert not host.volume.exists() and not host.broker.exists()
    assert "Nothing was copied" in said and str(host.home / DATA) in said and "rm -rf" not in said and "read by nothing" not in said, "the only copy of it is that in the home"


def test_MIG_15_the_old_directories_are_named_with_their_size_and_the_command_that_removes_them(script, host, capsys):
    state = host.home / STATE
    put(state / "runs/r.json"), put(state / ".hidden"), put(host.home / DATA / "data/p/f", "x" * 3_000_000), put(host.home / ".agent-workspaces/w/x")
    assert script.main(["--user", ME.pw_name]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines if line.startswith(f"    {host.home / DATA}  (3.0 MB)")] and [line for line in lines if line.startswith(f"    {state}  (")]
    [command] = [line.partition("this removes them: ")[2] for line in lines if "sudo rm -rf" in line]
    subprocess.run(["bash", "-ec", 'sudo() { "$@"; }\n' + command], check=True)
    assert command.startswith("sudo rm -rf ") and not any((host.home / place).exists() for place in (STATE, DATA, ".agent-workspaces"))


def test_a_long_copy_says_how_far_it_is(script, host, monkeypatch, capsys):
    monkeypatch.setattr(script, "TELL", 0)
    put(host.home / DATA / "data/p/f", "x" * 2_000_000)
    through(script, host.migration())
    lines = capsys.readouterr().out.splitlines()
    assert "  Copying 2.0 MB into the volume claude-sandbox-4711." in lines and "  2.0 MB of 2.0 MB" in lines


# --- what the user had entered ------------------------------------------------------------------------------------------------------------------


def entered(folder: Path, **files) -> Path:
    """What the version before had in its settings directory, by its files' paths."""
    for name, value in files.items():
        put(folder / name, value if isinstance(value, str) else json.dumps(value))
    return folder


def stored(host, service: str) -> dict:
    """{collection: {key: what it holds}} of what was entered, as the service of the new version reads it from what the script wrote."""
    from orchestration.host.storage import Storage
    from services.credentials.host import authentications
    from services.sandbox.host import settings
    home = host.volume.parent / "home"  # as a service's container has it
    if not home.exists():
        (home / ".local/state").mkdir(parents=True)
        os.rename(host.volume / "state", home / ".local/state/claude-sandbox")
    env = {"HOME": str(home)}
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(os, "geteuid", os.getuid)  # the services are not root
        if service == "sandbox":
            return settings.held(Storage("sandbox", settings.COLLECTION, env))
        return authentications.exported(Storage("credentials", authentications.COLLECTIONS, env))


PEM = "-----BEGIN RSA PRIVATE KEY-----\nx\n-----END RSA PRIVATE KEY-----\n"
KEY_FILE = {"type": "service_account", "client_email": "a@b"}


def test_MIG_17_the_services_find_what_the_user_had_entered_less_what_this_version_does_not_have(script, host, capsys):
    folder = entered(host.home / script.SETTINGS, **{
        "settings.json": {"groups": ["g"], "agents": {"claude": {"homeMount": False, "homeDir": "/x", "profiles": [{"name": "main", "auth": "tok"}]}}, "plugins": {"ca-certs": {"enabled": True, "dir": "/x"}}},
        "roles.json": {"coder": {"groupSettings": {"g": {"agents": {"claude": {"mcp": {"servers": ["s"], "connectors": []}}}}}}},
        "groups/g.json": {"agent": "claude", "agentProfile": "main"}, "groups/of-none.json": {}, "projects/app.json": {"group": "g"}, "projects/my müller.json": {"group": "g"}, "projects/.hidden.json": "no JSON",
        "auth.json": {"tok": {"type": "claude-token", "token": "a-secret-token"}, "app": {"type": "github-app", "appId": "1"}, "key": {"type": "gcp-service-account", "serviceAccount": "a@b"}},
        "auth-files/app/privateKey": PEM, "auth-files/key/credential": KEY_FILE, "auth-files/of-none/credential": "of nobody"})
    (folder / "projects/a-directory.json").mkdir()
    os.utime(folder / "auth-files/app/privateKey", (1000, 1000))
    assert script.main(["--user", ME.pw_name]) == 0
    said = capsys.readouterr().out
    credentials = host.volume / "state/credentials"
    assert {p.stat().st_mode & 0o777 for p in credentials.rglob("*") if p.is_file()} == {0o600} and {p.stat().st_mode & 0o777 for p in (credentials, *credentials.rglob("*")) if p.is_dir()} == {0o700}
    assert all(host.owners[str(p)] == (4711, ME.pw_gid) for p in (credentials, *credentials.rglob("*")))
    assert stored(host, "sandbox") == {
        "system": {"groups": ["g"], "agents": {"claude": {"profiles": [{"name": "main", "auth": "tok"}]}}, "plugins": {"ca-certs": {"enabled": True}}},
        "roles": {"coder": {"groupSettings": {"g": {"agents": {"claude": {"mcp": {"connectors": []}}}}}}},
        "group:g": {"agent": "claude", "agentProfile": "main"}, "project:app": {"group": "g"}, "project:my müller": {"group": "g"}}
    kept = stored(host, "credentials")
    assert set(kept["authentications"]) == {"tok", "app", "key"} and kept["authentications"]["tok"]["token"] == "a-secret-token"
    files = {name: {field: script.base64.b64decode(data).decode() for field, data in fields.items()} for name, fields in kept["authentication-files"].items()}
    assert files == {"app": {"privateKeyFile": PEM}, "key": {"credentialFile": json.dumps(KEY_FILE)}}
    notes = json.loads((host.volume.parent / "home/.local/state/claude-sandbox/credentials/file-notes/files").read_text())
    assert notes["app"]["privateKeyFile"] == {"kind": "RSA private key", "size": len(PEM), "modified": 1000} and notes["key"]["credentialFile"]["kind"] == "Service-account key"
    for key, where in (("homeMount", "claude, in settings.json"), ("homeDir", "claude, in settings.json"), ("dir", "ca-certs, in settings.json"), ("servers", "coder's mcp for the agent claude and the project group g, in roles.json")):
        assert [line for line in said.splitlines() if line.startswith(f"    {key} of ") and line.endswith(where)], said
    assert "Sign in again" not in said and "Without" not in said and "a-secret-token" not in said, "it says nothing where there is nothing to say"


def test_MIG_17_the_directory_is_the_one_that_the_environment_file_names_after_a_run_cut_short_once_that_file_is_gone_too(script, host, tmp_path, monkeypatch, capsys):
    """Regression of what it would do otherwise: the file goes with the copy done, and the next run, which copies anew, would take over an empty default directory."""
    entered(host.home / script.SETTINGS, **{"settings.json": "no JSON"})
    entered(tmp_path / "of mine", **{"roles.json": {"coder": {}}})
    put(host.home / script.ENVIRONMENT, f"PATH=/x\nSANDBOX_SETTINGS_DIR={os.path.realpath(tmp_path)}/of mine\n")
    with monkeypatch.context() as patched:
        patched.setattr(script.Migration, "remove_broker", lambda self: (_ for _ in ()).throw(KeyboardInterrupt()))
        patched.setattr(script, "STEPS", [(title, script.Migration.remove_broker if step.__name__ == "remove_broker" else step) for title, step in script.STEPS])
        assert script.main(["--user", ME.pw_name]) == 1
    assert not (host.home / script.ENVIRONMENT).exists() and script.SANDBOX in script.look(host.home)["units"]
    for sig in script.SIGNALS:
        script.signal.signal(sig, script.signal.SIG_DFL if sig != script.signal.SIGINT else script.signal.default_int_handler)
    capsys.readouterr()
    assert script.main(["--user", ME.pw_name]) == 0
    [line] = [line for line in capsys.readouterr().out.splitlines() if "Nothing reads" in line]
    assert line.endswith(f"rm -rf '{os.path.realpath(tmp_path)}/of mine'") and stored(host, "sandbox") == {"roles": {"coder": {}}}


def test_MIG_17_what_was_saved_as_the_sessions_ended_is_taken_over_too(script, host):
    folder = entered(host.home / script.SETTINGS, **{"roles.json": {}})
    m = host.migration()
    entered(folder, **{"roles.json": {"coder": {}}})
    through(script, m)
    assert stored(host, "sandbox") == {"roles": {"coder": {}}}


def test_MIG_07_what_was_entered_takes_room_too(script, host):
    entered(host.home / script.SETTINGS, **{"projects/app.json": {"group": "x" * 5000}, "auth.json": {}})
    assert host.migration().kept == 8192 + 4096


WRONG = {  # {what is wrong: (the file, what it holds or None for a link, what is said)}
    "no JSON": ("settings.json", '{"token": "a-secret', "settings.json is not JSON"), "not finite": ("groups/g.json", '{"a": NaN, "b": "a-secret"}', "groups/g.json is not JSON"),
    "no end": ("roles.json", "[" * 200_000, "roles.json is not JSON"), "a list": ("roles.json", '["a-secret"]', "roles.json is not a JSON object"),
    "a role that is a text": ("roles.json", '{"coder": "a-secret"}', "roles.json: the role coder is not a JSON object"), "an entry that is a text": ("auth.json", '{"tok": "a-secret"}', "auth.json: the authentication tok is not a JSON object"),
    "too large": ("projects/p.json", json.dumps({"a": "x" * (640 << 10)}), "projects/p.json holds more than 640 KiB"), "a file too large": ("auth-files/app/privateKey", "x" * ((640 << 10) + 1), "auth-files/app/privateKey holds more than 640 KiB"),
    "a link": ("projects/p.json", None, "projects/p.json is a symbolic link"), "a file's name": ("auth-files/a..b/privateKey", PEM, "auth-files/a..b: an authentication of that name has no file"),
    "a project's name": (f"projects/{'ä' * 100}.json", "{}", "is no name of a project")}


@pytest.mark.parametrize("what", WRONG)
def test_MIG_18_what_cannot_be_taken_over_stops_it_before_anything_ends_and_is_named_without_what_it_holds(script, host, tmp_path, capsys, what):
    name, holds, says = WRONG[what]
    folder = entered(host.home / script.SETTINGS, **{"settings.json": {"groups": ["g"]}, "auth.json": {n: {"type": "github-app", "appId": "1"} for n in ("app", "a..b")}})
    if holds is None:
        (folder / name).parent.mkdir()
        (folder / name).symlink_to(put(tmp_path / "of somebody", '{"a": "a-secret"}'))
    else:
        put(folder / name, holds)
    assert script.main(["--user", ME.pw_name]) == 1
    said = capsys.readouterr()
    assert says in said.err and str(folder) in said.err and "a-secret" not in said.out + said.err, said.err
    assert did(host, "stop") == [] and not host.volume.exists() and len(host.active) == len(script.UNITS)


def test_SEC_134_MIG_18_what_is_no_file_or_not_to_be_read_and_a_directory_that_is_a_link_stop_it(script, host, tmp_path):
    folder = entered(host.home / script.SETTINGS, **{"roles.json": {}})
    for name in ("settings.json", "auth.json"):
        os.mkfifo(folder / name) if name == "auth.json" else (folder / name).mkdir()
        with pytest.raises(script.Stop, match=f"{name} cannot be read: it is no file"):
            host.migration()
        os.unlink(folder / name) if name == "auth.json" else (folder / name).rmdir()
    if os.getuid():
        put(folder / "settings.json", "{}", 0)
        with pytest.raises(script.Stop, match="settings.json cannot be read: Permission denied"):
            host.migration()
        (folder / "settings.json").unlink()
    (folder / "projects").symlink_to(entered(tmp_path / "elsewhere", **{"p.json": {}}))
    with pytest.raises(script.Stop, match="projects is a symbolic link or no directory"):
        host.migration()


def test_MIG_19_the_agents_whose_login_the_runs_used_are_to_be_signed_in_to_again(script):
    system = {"agents": {"claude": {"profiles": [{"name": "with", "auth": "tok"}, {"name": "without"}]}, "copilot": {"profiles": [{"name": "with", "auth": "tok"}]}}}
    connectors = {"r": {"groupSettings": {"g": {"agents": {"claude": {"mcp": {"connectors": ["Drive"]}}}}}}}
    for group, roles, wanted in (({"agent": "claude", "agentProfile": "with"}, {}, []), ({"agent": "claude", "agentProfile": "without"}, {}, ["claude"]), ({}, {}, ["claude"]), ({"agent": "copilot", "agentProfile": "with"}, connectors, []),
                                 ({"agent": "copilot"}, {}, ["copilot"]), ({"agent": "deepseek"}, {}, []), ({"agent": "claude", "agentProfile": "with"}, connectors, ["claude"]), ({"agent": 7}, {"r": 7}, [])):
        assert script.logins({"system": system, "roles": roles, "group:g": group}) == wanted, group
    assert script.logins({"system": system, "roles": connectors, "project:p": {}}) == [], "no project group: no run"


def test_MIG_19_MIG_17_a_google_credential_that_rested_on_the_host_is_left_out_and_said_and_an_entry_whose_file_is_no_JSON_too(script, host, capsys):
    google = {"type": "gcp-service-account", "serviceAccount": "a@b"}
    program = {"type": "external_account", "credential_source": {"executable": {"command": "/usr/bin/get-it --secret-arg"}}}
    entered(host.home / script.SETTINGS, **{"auth.json": {"by-the-host": google, "by-a-program": google, "broken": google, "nobodys": {"type": "gcp-service-account"}}, "auth-files/by-a-program/credential": program,
                                            "auth-files/broken/credential": '{"private_key": "a-secret', "auth-files/nobodys/credential": KEY_FILE})
    assert script.main(["--user", ME.pw_name]) == 0
    said = capsys.readouterr().out
    lines = said.splitlines()
    assert "    by-the-host: it rested on the host's application default credentials" in lines and "    by-a-program: it rested on the program /usr/bin/get-it" in lines
    assert "    broken: its credential file is not JSON" in lines and "    nobodys: no serviceAccount" in lines and "secret" not in said
    kept = stored(host, "credentials")
    assert set(kept["authentications"]) == {"by-the-host", "by-a-program", "nobodys"} and set(kept["authentication-files"]) == {"nobodys"}


def test_AUTH_43_it_takes_and_refuses_the_credentials_that_the_new_version_does_and_calls_a_file_what_that_does(script):
    from acceptance import google_stub
    from interfaces.driver.host import settings_job
    for what, (held, names) in google_stub.OF_THE_HOST.items():
        assert names in script.rests_on(held) or what in ("nothing it says", "no type"), what
    good = [KEY_FILE, {"type": "authorized_user"}, google_stub.external({"url": "https://t.example.com/x", "headers": {}})]
    others = [{"type": "external_account", "credential_source": source} for source in (None, 7, {"url": 7}, {"url": "http://127.1/x"}, {"url": "http://a@localhost./x?y"}, {"url": "http://[::1/"}, {"environment_id": "aws1"}, {"certificate": 7}, {"executable": 7}, {"executable": {"command": " "}})]
    for held in (*good, *others, [], 7, *(held for held, _ in google_stub.OF_THE_HOST.values())):
        assert bool(script.rests_on(held)) == bool(settings_job.rests_on(json.dumps(held).encode())), held
    for data, field in ((PEM, "privateKeyFile"), ("x", "privateKeyFile"), (PEM.replace("RSA ", ""), "privateKeyFile"), (PEM.replace("RSA", "OPENSSH"), "privateKeyFile"), *((json.dumps(held), "credentialFile") for held in good)):
        assert script.kind_of(data.encode(), field) == settings_job.described(data.encode(), field)


def test_MIG_17_a_things_key_is_the_one_that_the_sandbox_service_has_for_it(script):
    from services.sandbox.host import settings
    for name in ("system", "roles", "group:g", "project:a.b", "project:a..b", "project:-a", "project:my project", "project:müller", f"project:{'x' * 150}", "project:a+b", "project:.x"):
        assert script.key_of(name) == settings.key_of(name), name


def test_MIG_19_the_command_that_removes_the_settings_directory_never_removes_the_home(script, host, capsys):
    entered(host.home, **{"roles.json": {}, "mine": "mine"})
    put(host.home / script.ENVIRONMENT, f"SANDBOX_SETTINGS_DIR={host.home}\n")
    assert script.main(["--user", ME.pw_name]) == 0
    [line] = [line for line in capsys.readouterr().out.splitlines() if "Nothing reads" in line]
    subprocess.run(["bash", "-ec", line.partition("this removes it: ")[2]], check=True)
    assert (host.home / "mine").exists() and not (host.home / "roles.json").exists()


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


@pytest.mark.parametrize("name, taken", [("ä" * 60, True), ("ä" * 61, False), ("x" * 121, False), ("a\nb", False)])
def test_MIG_17_a_projects_name_that_no_save_takes_stops_it_and_is_named(script, host, name, taken):
    """Regression (review of #568): it was taken over, and could then not be saved."""
    from interfaces.driver.host import settings_job
    entered(host.home / script.SETTINGS, **{f"projects/{name}.json": {}})
    if taken:
        assert settings_job.named(f"project:{name}") and host.migration()
    else:
        with pytest.raises(ValueError):
            settings_job.named(f"project:{name}")
        with pytest.raises(script.Stop, match="is no name of a project"):
            host.migration()
