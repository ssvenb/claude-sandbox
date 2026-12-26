"""src/interfaces/driver/host/installer.py: the drivers' manifests (driver.json) as install.sh and
install-host.sh take them, install.sh's arguments against the flags they declare, and the units the
core writes for them (ARCHITECTURE.md, "Anatomy of a driver"). install.sh and install-host.sh running
it over a host of stand-ins are tests/test_install.py's."""
import hashlib
import hmac
import json
import subprocess
import sys
from pathlib import Path

import pytest
from support.harness import REPO

from interfaces.driver.host import installer

WEB_LIKE = {
    "name": "w", "description": "a server",
    "flags": [{"name": "--bind", "value": "HOST", "help": "listen on HOST",
               "unitArgs": {"unit": "w.service", "args": ["--bind", "{value}"]}},
              {"name": "--fast", "help": "a switch"}],
    "launchers": [{"name": "w", "command": "serve.sh"}],
    "units": [{"name": "w.service", "description": "w's server", "command": "serve.sh", "after": ["network-online.target"]}],
}


def drivers(tmp_path, **manifests):
    """Drivers under tmp_path/drivers: name → its manifest (a dict, a string as the file's text, None for none)."""
    for name, manifest in manifests.items():
        (tmp_path / "drivers" / name).mkdir(parents=True)
        if manifest is not None:
            text = manifest if isinstance(manifest, str) else json.dumps(manifest)
            (tmp_path / "drivers" / name / "driver.json").write_text(text)
    return installer.load(tmp_path)


# --- the manifest (INST-57, INST-58, INST-59) ---------------------------------------------------------

def test_a_manifest_is_taken_with_its_defaults():
    m = installer.check("d.json", {"units": [{"name": "u.service", "command": "serve.sh"}]})
    assert m["launchers"] == [] and m["flags"] == []
    assert m["units"] == [{"name": "u.service", "description": "u.service", "command": "serve.sh", "after": []}]
    assert installer.check("d.json", WEB_LIKE)["flags"][1] == {"name": "--fast", "value": None, "help": "a switch", "unitArgs": None}


@pytest.mark.parametrize("manifest, says", [
    ([], "the manifest is not an object"),
    ({"hooks": []}, "the manifest has no key hooks"),
    ({"launchers": {}}, "launchers is not a list"),
    ({"launchers": [{"name": "x"}]}, "launchers[0] lacks command"),
    ({"launchers": [{"name": "x y", "command": "a"}]}, "launchers[0].name is not a command's name"),
    ({"launchers": [{"name": "x", "command": "/bin/sh"}]}, "launchers[0].command is not a path relative to"),
    ({"units": [{"name": "u", "command": "a"}]}, "units[0].name is not a unit's name"),
    ({"units": [{"name": "u.service", "command": "../../evil"}]}, "units[0].command is not a path inside"),
    ({"units": [{"name": "u.service", "command": "a", "user": "root"}]}, "units[0] has no key user"),
    ({"units": [{"name": "u.service", "command": "a", "description": "x\nExecStartPre=/bin/evil"}]}, "units[0].description is not a line"),
    ({"units": [{"name": "u.service", "command": "a", "after": ["x y"]}]}, "units[0].after is not a unit's name"),
    ({"flags": [{"name": "bind"}]}, "flags[0].name is not a flag"),
    ({"flags": [{"name": "--b", "value": ""}]}, "flags[0].value is empty"),
    ({"flags": [{"name": "--b", "unitArgs": {"unit": "other.service", "args": []}}]}, "none of this driver's units"),
    ({"skipFlag": "--no-x"}, "the manifest has no key skipFlag"),  # no flag of its own skips a driver: --skip does
    ({"launchers": [{"name": "x", "command": "a"}, {"name": "x", "command": "b"}]}, "the launcher x is declared twice"),
    ({"units": [{"name": "u.service", "command": "a"}],
      "flags": [{"name": "--a", "unitArgs": {"unit": "u.service", "args": []}},
                {"name": "--b", "unitArgs": {"unit": "u.service", "args": []}}]}, "another flag's unitArgs are for u.service"),
])
def test_what_is_not_a_manifest_is_refused_naming_the_file(manifest, says):
    with pytest.raises(installer.Refused, match="^drivers/d/driver.json: ") as e:
        installer.check("drivers/d/driver.json", manifest)
    assert says in str(e.value)


def test_a_manifest_that_is_not_json_is_refused_naming_the_file(tmp_path):
    with pytest.raises(installer.Refused, match=r"drivers/b/driver.json: not valid JSON"):
        drivers(tmp_path, a={}, b="{not json")


def test_a_driver_without_a_manifest_is_one_that_gets_nothing(tmp_path):
    found = drivers(tmp_path, a=None, b=WEB_LIKE)
    (tmp_path / "drivers/__pycache__").mkdir()
    assert [(d.name, d.manifest is None) for d in found] == [("a", True), ("b", False)]
    assert [d.name for d in installer.load(tmp_path)] == ["a", "b"]  # not __pycache__


@pytest.mark.parametrize("a, b, says", [
    ({"launchers": [{"name": "x", "command": "a"}]}, {"launchers": [{"name": "x", "command": "b"}]}, "the launcher x"),
    ({"units": [{"name": "u.service", "command": "a"}]}, {"units": [{"name": "u.service", "command": "b"}]}, "the unit u.service"),
    ({"flags": [{"name": "--x"}]}, {"flags": [{"name": "--x"}]}, "the flag --x"),
])
def test_what_two_drivers_declare_both_is_refused_naming_both(tmp_path, a, b, says):
    """INST-60."""
    with pytest.raises(installer.Refused, match="drivers/a/driver.json and drivers/b/driver.json both declare " + says):
        drivers(tmp_path, a=a, b=b)


@pytest.mark.parametrize("flag", ["--yes", "--skip", "--project", "--no-launchers", "--help"])
def test_a_driver_may_not_declare_one_of_install_sh_s_own_flags(tmp_path, flag):
    """INST-60."""
    with pytest.raises(installer.Refused, match=f"drivers/a/driver.json declares the flag {flag}, which is install.sh's own"):
        drivers(tmp_path, a={"flags": [{"name": flag}]})


# --- install.sh's arguments (INST-26, INST-53, INST-55, INST-61, INST-62) ----------------------------

@pytest.fixture
def two(tmp_path):
    return drivers(tmp_path, w=WEB_LIKE, o={"flags": [{"name": "--other", "value": "X"}]}, bare=None)


def test_install_sh_s_own_arguments_and_the_drivers_flags(two):
    a = installer.parse(two, ["--yes", "--group", "g", "--project", "p1", "--project", "p2", "--bind", "h",
                              "--fast", "--other", "o", "--no-launchers", "--dev"])
    assert (a.yes, a.dev, a.launchers, a.group, a.projects, a.skip) == (True, True, False, "g", ["p1", "p2"], [])
    assert a.flags == {"w": {"--bind": "h", "--fast": "1"}, "o": {"--other": "o"}}
    plan = installer.assignments(a)
    assert "YES=1 DEV=1 LAUNCHERS=0 HELP=0 GROUP=g" in plan and "PROJECTS=(p1 p2)" in plan


def test_skip_names_a_driver(two):
    """INST-26."""
    assert installer.parse(two, ["--skip", "o", "--skip", "bare"]).skip == ["o", "bare"]


def test_skip_with_a_driver_that_is_not_there_is_refused_naming_those_there(two):
    """INST-53."""
    with pytest.raises(installer.Refused, match="--skip nope: no such driver; the drivers under drivers/ are: bare, o, w"):
        installer.parse(two, ["--skip", "nope"])


def test_a_skipped_drivers_flag_is_ignored_and_said(two):
    """INST-55."""
    a = installer.parse(two, ["--bind", "h", "--skip", "w", "--other", "o"])
    assert a.flags == {"o": {"--other": "o"}}
    assert a.ignored == ["--bind is the w driver's, which is skipped: ignored."]


@pytest.mark.parametrize("argv, says", [
    (["--nope"], "Unknown argument: --nope"),
    (["--no-web"], "Unknown argument: --no-web"),  # no driver declares a flag that skips it
    (["--no-w"], "Unknown argument: --no-w"),
    (["--bind"], "--bind needs HOST."),
    (["--skip"], "--skip needs a driver's name."),
    (["--group"], "--group needs a project group's name."),
])
def test_an_argument_that_is_nobodys_is_a_usage_error(two, argv, says):
    """INST-61."""
    with pytest.raises(installer.Usage, match=says):
        installer.parse(two, argv)


def test_help_lists_every_drivers_flag_with_its_driver_and_help(two):
    """INST-62."""
    text = installer.flags_help(two)
    assert "--bind HOST" in text and "[w] listen on HOST" in text and "[w] a switch" in text
    assert "--other X" in text and "[o]" in text


def test_main_says_a_usage_error_with_status_2_and_a_refusal_with_1(two, tmp_path, capsys):
    assert installer.main(["args", str(tmp_path), "--nope"]) == 2
    assert installer.main(["args", str(tmp_path), "--skip", "nope"]) == 1
    assert "❌ install.sh: --skip nope" in capsys.readouterr().err


def test_main_names_install_host_sh_in_a_refusal_of_its_check_and_install_sh_again_after(tmp_path, capsys):
    """LOG-39: `check` is install-host.sh's: its refusal names install-host.sh; install.sh's ops name install.sh."""
    (tmp_path / "drivers/x").mkdir(parents=True)
    (tmp_path / "drivers/x/driver.json").write_text("not json")
    assert installer.main(["check", str(tmp_path)]) == 1
    assert capsys.readouterr().err.startswith("❌ install-host.sh: ")
    assert installer.main(["args", str(tmp_path)]) == 1
    assert capsys.readouterr().err.startswith("❌ install.sh: ")


# --- the units the core writes (INST-66, INST-69) ----------------------------------------------

def test_a_flag_reaches_the_hook_as_its_variable():
    assert installer.flag_env("--bind") == "DRIVER_FLAG_BIND"
    assert installer.flag_env("--allow-host") == "DRIVER_FLAG_ALLOW_HOST"


def test_a_user_unit_runs_the_command_with_install_sh_s_path():
    unit = installer.check("d", WEB_LIKE)["units"][0]
    text = installer.user_unit(unit, "/c/drivers/w/serve.sh", "/usr/bin:/bin")
    assert text == ("[Unit]\nDescription=w's server\nAfter=network-online.target\n\n"
                    '[Service]\nExecStart=/c/drivers/w/serve.sh\nEnvironment="PATH=/usr/bin:/bin"\n'
                    "Restart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n")


def test_a_user_unit_gets_install_sh_s_path_character_for_character():
    """INST-69: systemd expands no `$` in Environment=, so a `$` in the PATH is written as it is (only
    its specifiers, %, are doubled); in ExecStart=, which systemd does expand, `$` is still doubled."""
    unit = installer.check("d", WEB_LIKE)["units"][0]
    text = installer.user_unit(unit, "/c$x/drivers/w/serve.sh", "/opt/$tools/bin:/opt/100%:/usr/bin")
    assert 'Environment="PATH=/opt/$tools/bin:/opt/100%%:/usr/bin"\n' in text
    assert 'ExecStart="/c$$x/drivers/w/serve.sh"\n' in text


@pytest.mark.parametrize("word, quoted", [
    ("/c/serve.sh", "/c/serve.sh"),
    ("/my checkout/serve.sh", '"/my checkout/serve.sh"'),
    ("100%", '"100%%"'),
    ("$HOME", '"$$HOME"'),
    ('a"b', '"a\\"b"'),
])
def test_a_word_of_a_units_command_is_taken_literally_by_systemd(word, quoted):
    assert installer.systemd_quote(word) == quoted


# --- the unit this process runs in (INST-71, WEB-236) -----------------------------------------------

@pytest.mark.parametrize("cgroup, own", [
    ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/claude-sandbox-web.service\n",
     ("claude-sandbox-web.service", ["--user"])),
    ("0::/system.slice/claude-sandbox-web.service\n", ("claude-sandbox-web.service", [])),
    ("0::/system.slice/x.service/worker\n", ("x.service", [])),  # a subgroup of the service's own
    ("12:cpu:/\n1:name=systemd:/user.slice/user-1000.slice/user@1000.service/app.slice/a.service\n",
     ("a.service", ["--user"])),  # cgroup v1
    ("0::/user.slice/user-1000.slice/session-1.scope\n", None),  # a login shell: in no service
])
def test_own_unit_is_read_from_the_cgroup(tmp_path, monkeypatch, cgroup, own):
    (tmp_path / "cgroup").write_text(cgroup)
    monkeypatch.setenv("CLAUDE_SANDBOX_CGROUP", str(tmp_path / "cgroup"))
    assert installer.own_unit() == own


def test_an_unreadable_cgroup_is_an_error_and_inside_no_unit(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_SANDBOX_CGROUP", str(tmp_path / "none"))
    with pytest.raises(OSError):
        installer.own_unit()
    assert installer.inside("a.service") is False


def test_inside_the_unit_of_the_cgroup_and_no_other(tmp_path, monkeypatch):
    """INST-71: install.sh run by the web UI's Update and restart is in its unit."""
    (tmp_path / "cgroup").write_text("0::/system.slice/a.service\n")
    monkeypatch.setenv("CLAUDE_SANDBOX_CGROUP", str(tmp_path / "cgroup"))
    assert installer.inside("a.service") and not installer.inside("b.service")


# --- the sandbox's services (SVC-02..SVC-06, SVC-29) ---------------------------------------------------

class Completed:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode


@pytest.mark.parametrize("said, started", [
    ("ActiveState=active\nActiveEnterTimestamp=@1700000000\n", 1700000000.0),
    ("ActiveState=active\nActiveEnterTimestamp=Tue 2023-11-14 22:13:20 UTC\n", 1700000000.0),
    ("ActiveState=inactive\nActiveEnterTimestamp=@1700000000\n", None),
    ("ActiveState=active\nActiveEnterTimestamp=\n", None),
    ("", None),
])
def test_a_units_start_is_read_from_systemctl_show(monkeypatch, said, started):
    """SVC-06: when the running daemon started, as `systemctl --user show` says it (unix or its own words)."""
    monkeypatch.setattr(installer.subprocess, "run", lambda *a, **k: Completed(said))
    assert installer.unit_started("x.service") == started


def install_of(tmp_path, monkeypatch, services):
    """An Install over a checkout of tmp_path whose src/services/<name>/service.json are `services`."""
    for name, manifest in services.items():
        (tmp_path / "src/services" / name).mkdir(parents=True)
        (tmp_path / "src/services" / name / "service.json").write_text(json.dumps(manifest))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return installer.Install(tmp_path, [], installer.parse([], []))


UNIT = "claude-sandbox-sandbox.service"
SERVICE = {"name": "sandbox", "description": "d", "command": "host/daemon.py", "port": 17812}


def test_the_services_manifests_are_read_and_checked(tmp_path, monkeypatch):
    """SVC-02, SVC-73: {name, description, command, port}, the command a path in the service's folder, the port one an
    unprivileged user has and the kernel gives no outgoing connection; `runtime` and `storage` true or false. A service names no
    job command, and does not say that it has jobs (SVC-41)."""
    good = {**SERVICE, "runtime": True, "storage": False}
    i = install_of(tmp_path, monkeypatch, {"credentials": good})
    assert i.service_manifests() == [("credentials", good)]
    without = lambda key: {k: v for k, v in SERVICE.items() if k != key}  # noqa: E731
    for bad, says in ((({**SERVICE, "name": "c.service"}), "name is not a service's name"), (without("description"), "lacks description"),
                      (without("port"), "lacks port"), ({**SERVICE, "command": "../x"}, "command is not a path inside"),
                      ({**SERVICE, "more": 1}, "has no key more"), ({**SERVICE, "jobs": True}, "has no key jobs"),
                      ({**SERVICE, "runtime": 1}, "runtime is true or false, not 1"),
                      *(({**SERVICE, "port": port}, "port is a number from 1024 to 32767") for port in (80, 32768, "17812", True, 17812.0))):
        (tmp_path / "src/services/credentials/service.json").write_text(json.dumps(bad))
        with pytest.raises(installer.Refused, match="service.json") as e:
            i.service_manifests()
        assert says in str(e.value)


def token(identity, key):
    return f"{identity}.{hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()}"


def test_the_service_key_is_32_random_bytes_for_the_user_alone_and_kept(tmp_path, monkeypatch):
    """SVC-29."""
    i = install_of(tmp_path, monkeypatch, {})
    i.service_key()
    key = tmp_path / "home/.local/state/claude-sandbox/service.key"
    first = key.read_bytes()
    assert len(first) == 32 and oct(key.stat().st_mode)[-3:] == "600"
    i.service_key()
    assert key.read_bytes() == first


def test_SEC_99_the_drivers_and_the_executors_tokens_lie_beside_the_key_each_the_users_alone(tmp_path, monkeypatch, capsys):
    """SEC-99, SEC-100: written with a new key, kept as they are by the next install; one that is another key's, a link, or
    open to others is written anew, the link's target untouched."""
    i = install_of(tmp_path, monkeypatch, {})
    i.service_key()
    state = tmp_path / "home/.local/state/claude-sandbox"
    files = {name: state / f"{name}.token" for name in ("driver", "executor")}
    right = {name: token(name, (state / "service.key").read_bytes()) for name in files}
    assert {name: f.read_text() for name, f in files.items()} == right
    assert {oct(f.stat().st_mode)[-3:] for f in files.values()} == {"600"}
    said = capsys.readouterr().out
    assert all(str(f) in said for f in (state / "service.key", *files.values()))
    inodes = {name: f.stat().st_ino for name, f in files.items()}
    i.service_key()
    assert {name: f.stat().st_ino for name, f in files.items()} == inodes and capsys.readouterr().out == ""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text(right["driver"])
    elsewhere.chmod(0o600)
    files["driver"].unlink()
    files["driver"].symlink_to(elsewhere)
    files["executor"].chmod(0o640)
    i.service_key()
    assert not files["driver"].is_symlink() and elsewhere.read_text() == right["driver"]
    assert {name: f.read_text() for name, f in files.items()} == right and oct(files["executor"].stat().st_mode)[-3:] == "600"
    (state / "service.key").write_bytes(b"k" * 32)  # another key: no token of the one before holds
    i.service_key()
    assert {name: f.read_text() for name, f in files.items()} == {name: token(name, b"k" * 32) for name in files}
    assert not list(state.glob(".*"))  # nothing of the writing left


def test_a_key_that_cannot_be_read_is_warned_of_and_no_token_is_written(tmp_path, monkeypatch, capsys):
    """SVC-30: the services say what is wrong with it; the install goes on."""
    i = install_of(tmp_path, monkeypatch, {})
    state = tmp_path / "home/.local/state/claude-sandbox"
    state.mkdir(parents=True)
    (state / "service.key").symlink_to(state / "nowhere")
    i.service_key()
    assert "service.key cannot be read" in capsys.readouterr().err and not list(state.glob("*.token"))


# --- the unit of the user's job executor (JOB-03, SVC-05) -------------------------------------------------

@pytest.fixture
def units(tmp_path, monkeypatch):
    """An install over two services, systemctl stood in for: `.calls`, `.active` the units that run, `.changed` those a
    file of which changed, `.new_key` whether the key is."""
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)  # the units in the test's HOME, never a shared one
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    i = install_of(tmp_path, monkeypatch, {"sandbox": SERVICE, "poll": {**SERVICE, "name": "poll"}})
    i.register_executor = lambda systemd: i.executor_unit(systemd, i.service_manifests())
    i.calls, i.active, i.changed, i.new_key = [], set(), set(), False
    monkeypatch.setattr(installer.Install, "rekeyed", lambda self, unit: i.new_key)

    def systemctl(*a):
        i.calls.append(a[1:])
        if a[1] == "enable":
            i.active.add(a[-1])
        return a[-1] in i.active if a[1] == "is-active" else True
    monkeypatch.setattr(installer, "systemctl", systemctl)
    monkeypatch.setattr(installer, "restart", lambda unit, *_: i.calls.append(("restart", unit)))
    monkeypatch.setattr(installer.Install, "updated", lambda self, unit, loads: unit in i.changed)
    return i


JOBS = "claude-sandbox-jobs.service"


def restarted(i) -> list:
    return [c[-1] for c in i.calls if c[0] == "restart"]


def test_JOB_03_STK_01_the_users_job_executor_has_a_unit_and_no_service_has(units, tmp_path):
    """Enabled and started; written once: the next install changes nothing and restarts nothing."""
    units.register_executor(True)
    text = (units.units / JOBS).read_text()
    assert f"ExecStart={tmp_path}/src/interfaces/driver/host/executor.py\n" in text and "Restart=on-failure" in text
    assert 'Environment="PATH=/usr/bin:/bin"' in text and "TOKEN" not in text  # its token its own file's (SEC-99)
    assert [p.name for p in units.units.iterdir()] == [JOBS] and units.active == {JOBS} and restarted(units) == []
    units.calls.clear()
    units.register_executor(True)
    assert {c[0] for c in units.calls} == {"is-active"}


def test_JOB_03_the_executor_is_restarted_where_its_files_changed_or_the_key_is_new(units, capsys):
    """JOB-03, SEC-99: with the token of the key before no service would take it."""
    units.register_executor(True)
    units.changed = {JOBS}
    units.register_executor(True)
    assert restarted(units) == [JOBS] and f"{JOBS} (restarted: its files changed since it started)" in capsys.readouterr().out
    units.calls.clear()
    units.changed, units.new_key = set(), True
    units.register_executor(True)
    assert restarted(units) == [JOBS] and "restarted: the services have a new key" in capsys.readouterr().out
    units.calls.clear()
    units.active.clear()  # it does not run: it is started, and needs no restart
    units.register_executor(True)
    assert restarted(units) == [] and units.active == {JOBS}


def test_SVC_05_without_systemd_no_unit_is_written_and_the_executors_is_named_with_the_services(units, capsys):
    units.register_executor(False)
    assert units.calls == [] and not units.units.exists() and f"without them: poll, sandbox, and the job executor {JOBS}" in capsys.readouterr().err


# --- the services' containers (STK-06, STK-09, STK-12) ---------------------------------------------------

@pytest.fixture
def stack(units, monkeypatch, tmp_path):
    """`units` with the install's own programs stood in for, each a call of `.calls`, the last part of its path and its arguments, among systemctl's; `.fails` those that
    fail; `.running` what ending.py says of the sessions of before."""
    units.fails, units.running = set(), None

    def run(argv, **how):
        units.calls.append(("program", Path(argv[2]).name, *argv[3:-1]))
        assert argv[-1] == str(units.root) and argv[1] == "-I"
        assert Path(argv[0]) == (tmp_path / ".venv/bin/python" if units.calls[-1][1] in ("ending.py", "answering.py") else Path(sys.executable))  # SVC-86
        assert ("stdout" in how and how["stdout"] == subprocess.PIPE) is (units.calls[-1][1:] == ("ending.py", "running"))
        return Completed(json.dumps(units.running), returncode=1 if units.calls[-1][1:] in units.fails else 0)
    monkeypatch.setattr(installer.subprocess, "run", run)
    monkeypatch.setattr(installer.Install, "lingering", lambda self: None)
    monkeypatch.setattr(installer.Install, "systemd", lambda self: units.runs)
    monkeypatch.setattr(installer.Install, "service_key", lambda self: None)
    units.runs = True
    return units


OLD = "claude-sandbox-poll.service"


def test_STK_12_an_earlier_versions_units_go_between_the_images_build_and_the_stack(stack):
    """The files, their links and their drop-ins; none of the sandbox service's being there, no session is looked for."""
    installer.write(stack.units / OLD, "[Service]\n")
    wants = stack.units / "default.target.wants"
    wants.mkdir()
    (wants / OLD).symlink_to(stack.units / OLD)
    installer.write(stack.units / f"{OLD}.d/x.conf", "[Service]\n")
    stack.run()
    done = [c for c in stack.calls if c[0] == "program" or OLD in c]
    assert done == [("program", "stack.py", "check"), ("program", "stack.py", "build"), ("disable", "--now", OLD), ("reset-failed", OLD),
                    ("program", "stack.py", "up"), ("program", "answering.py")]
    assert not [p for p in stack.units.rglob("*") if OLD in p.name]


RUNNING = [{"id": "0a", "project": "app", "title": "Fix\x1b[2J it\nnow"}, {"id": "0b", "project": "@team", "title": ""}]
LOST = "what their agents have not pushed from /workspace is lost"


def of_before(stack) -> list:
    """What was done of the sessions, the units and the stack."""
    return [c[1:] if c[0] == "program" else c for c in stack.calls if c[0] in ("program", "disable")]


def test_STK_19_STK_20_the_sessions_of_before_end_before_any_unit_does_and_are_named_once_the_stack_is_up(stack, capsys, monkeypatch):
    for name in (OLD, UNIT):
        installer.write(stack.units / name, "[Service]\n")
    stack.running, said = RUNNING, {}
    ran = installer.subprocess.run

    def run(argv, **how):
        said[tuple(argv[3:-1])] = capsys.readouterr().out
        return ran(argv, **how)
    monkeypatch.setattr(installer.subprocess, "run", run)
    stack.run()
    assert of_before(stack)[:8] == [("stack.py", "check"), ("stack.py", "build"), ("ending.py", "running"), ("ending.py", "stop", "0a", "0b"), ("disable", "--now", OLD), ("disable", "--now", UNIT),
                                    ("stack.py", "up"), ("answering.py",)]
    assert said["stop", "0a", "0b"] == f"  This update ends 2 running sessions: {LOST}\n"
    assert "0a" not in said["up",]
    assert "  Each session that ended can be resumed, with its conversation:\n    0a  app  Fix [2J it now\n    0b  @team\n" in said[()]
    assert [p.name for p in stack.units.iterdir() if p.name in (OLD, UNIT)] == []


@pytest.mark.parametrize("running, then", [([], [("ending.py", "stop")]), (None, [])], ids=["none runs", "it does not answer"])
def test_STK_20_with_no_session_to_end_nothing_is_said_of_any(stack, capsys, running, then):
    """A run may be ending still, its session over: that is waited for; where nobody answers there is nobody to wait for."""
    installer.write(stack.units / UNIT, "[Service]\n")
    stack.running = running
    stack.run()
    assert [c for c in of_before(stack) if c[0] == "ending.py"] == [("ending.py", "running"), *then]
    assert "resumed" not in (said := capsys.readouterr().out) and "/workspace" not in said and not (stack.units / UNIT).exists()


def test_STK_20_the_sessions_that_ended_are_named_also_where_the_stack_does_not_come_up(stack, capsys):
    """The next install finds none of them running, and could not say it."""
    installer.write(stack.units / UNIT, "[Service]\n")
    stack.running, stack.fails = RUNNING[:1], {("stack.py", "up")}
    with pytest.raises(installer.Stopped):
        stack.run()
    said = capsys.readouterr().out
    assert f"This update ends 1 running session: {LOST}" in said and "0a  app  Fix" in said


@pytest.mark.parametrize("failing, left", [(("stack.py", "check"), True), (("stack.py", "build"), True), (("stack.py", "up"), False)])
def test_STK_09_a_step_that_fails_ends_the_install_and_the_units_of_before_serve_until_there_is_an_image(stack, failing, left):
    for name in (OLD, UNIT):
        installer.write(stack.units / name, "[Service]\n")
    stack.running, stack.fails = RUNNING, {failing}
    with pytest.raises(installer.Stopped):
        stack.run()
    assert stack.calls[-1] == ("program", *failing) and {(stack.units / n).exists() for n in (OLD, UNIT)} == {left} and not (stack.units / JOBS).exists()
    assert left is not (("ending.py", "stop", "0a", "0b") in of_before(stack))


def test_a_new_key_reaches_the_executors_unit_though_the_install_that_wrote_it_was_stopped(stack, monkeypatch, tmp_path):
    """Regression: that the key is new was known to the install that wrote it alone; the next found one there, and left it on the key of before for good."""
    key = tmp_path / "home/.local/state/claude-sandbox/service.key"
    monkeypatch.undo()  # but for what this test needs: the key is written as it is
    for name, value in {"HOME": str(tmp_path / "home"), "PATH": "/usr/bin:/bin"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    calls, active, started, fails = [], set(), {}, set()

    def systemctl(*a):
        calls.append(a[1:])
        if a[1] in ("enable", "restart"):
            active.add(a[-1])
            started[a[-1]] = installer.time.time()
        return a[-1] in active if a[1] == "is-active" else True

    def run(argv, **how):
        return Completed(returncode=1 if argv[-2] in fails else 0) if "-I" in argv else Completed("me")
    monkeypatch.setattr(installer, "systemctl", systemctl)
    monkeypatch.setattr(installer, "unit_started", started.get)
    monkeypatch.setattr(installer, "inside", lambda unit: False)
    monkeypatch.setattr(installer.subprocess, "run", run)
    monkeypatch.setattr(installer.Install, "lingering", lambda self: None)
    monkeypatch.setattr(installer.Install, "systemd", lambda self: True)

    def install():
        calls.clear()
        installer.Install(tmp_path, [], installer.parse([], [])).run()
        return [c[-1] for c in calls if c[0] == "restart"]
    assert install() == [] and active == {JOBS, installer.SWEEP_TIMER}
    installer.time.sleep(0.05)
    assert install() == []  # nothing is new
    key.unlink()
    fails.add("up")
    with pytest.raises(installer.Stopped):
        install()
    assert key.is_file()
    installer.time.sleep(0.05)
    fails.clear()
    assert install() == [JOBS]
    assert install() == []


TWO = {"units": [{"name": "w.service", "command": "serve.sh"}, {"name": "w-2.service", "command": "serve.sh"}]}


def test_INST_152_a_driver_whose_code_changed_is_restarted_once_the_services_answer(stack, tmp_path, monkeypatch, capsys):
    """Each of its units, after answering.py; the look goes over its own directory and what every driver asks the services with; one that does not come up is said, and one this runs in is its caller's to restart."""
    stack.drivers = drivers(tmp_path, w=TWO, other={"units": [{"name": "o.service", "command": "serve.sh"}]})
    monkeypatch.setattr(installer.Install, "register", lambda self, d, u: None)
    looked, fails = {}, set()
    monkeypatch.setattr(installer.Install, "updated", lambda self, unit, loads: looked.update({unit: loads}) or unit.startswith("w"))
    monkeypatch.setattr(installer, "inside", lambda unit: unit in fails and "inside" in fails)
    monkeypatch.setattr(installer, "restart", lambda unit: stack.calls.append(("restart", unit)) or unit not in fails)
    stack.run()
    done = [c for c in stack.calls if c[0] == "program" or c[0] == "restart"]
    assert done[-3:] == [("program", "answering.py"), ("restart", "w.service"), ("restart", "w-2.service")]
    assert looked["w.service"] == ["drivers/w", "src/interfaces", "src/services/interface", "src/common"] and looked["o.service"][0] == "drivers/other"
    assert capsys.readouterr().out.count("its files changed since it started") == 2
    fails.add("w.service")
    stack.run()
    said = capsys.readouterr()
    assert "w.service did not start again" in said.err and "w-2.service" not in said.err
    fails.add("inside")
    stack.run()
    assert "did not start again" not in capsys.readouterr().err


def test_restart_says_whether_it_did(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(installer, "systemctl", lambda *a: asked.append(a) or True)
    monkeypatch.setattr(installer, "inside", lambda unit: unit == "mine.service")
    assert installer.restart("mine.service") is False and "by what runs this install" in capsys.readouterr().out and asked == []
    assert installer.restart("other.service") is True and asked == [("--user", "restart", "other.service")]


def test_SVC_05_without_systemd_none_of_the_installs_programs_for_the_stack_runs(stack, capsys):
    stack.runs = False
    stack.run()
    assert [c for c in stack.calls if c[0] == "program"] == []


@pytest.mark.parametrize("said, on", [("Linger=yes\n", True), ("Linger=no\n", False), ("", False)])
def test_lingering_off_stops_the_install_naming_enable_linger(tmp_path, monkeypatch, said, on):
    """SVC-04."""
    i = install_of(tmp_path, monkeypatch, {})
    i.user = "me"
    monkeypatch.setattr(installer.subprocess, "run", lambda *a, **k: Completed(said))
    if on:
        i.lingering()
    else:
        with pytest.raises(installer.Refused, match="sudo loginctl enable-linger me"):
            i.lingering()


@pytest.mark.parametrize("changed, restarts", [
    ("src/interfaces/driver/host/executor.py", True), ("src/interfaces/service/host/client.py", True), ("src/services/interface/wire.py", True), ("src/common/host/__init__.py", True),
    ("src/interfaces/plugin/host/x.py", False), ("src/services/poll/host/daemon.py", False), ("src/interfaces/driver/tests/unit/test_x.py", False),
])
def test_JOB_03_a_running_daemon_is_updated_when_a_file_it_was_started_from_is_newer_than_its_start(tmp_path, monkeypatch, changed, restarts):
    """JOB-03, INST-152: of the folders it loads its code from, and no other, nor a test."""
    import os
    i = install_of(tmp_path, monkeypatch, {})
    code = tmp_path / changed
    code.parent.mkdir(parents=True, exist_ok=True)
    code.write_text("")
    os.utime(code, (1000, 1000))
    monkeypatch.setattr(installer, "unit_started", lambda unit: 2000.0)
    assert not i.updated(JOBS, installer.EXECUTOR_FROM)
    os.utime(code, (3000, 3000))
    assert i.updated(JOBS, installer.EXECUTOR_FROM) is restarts
    moved = tmp_path / "tests/__pycache__/checkout"  # wherever the checkout itself lies
    moved.parent.mkdir(parents=True)
    moved.symlink_to(tmp_path)
    i.root = moved
    assert i.updated(JOBS, installer.EXECUTOR_FROM) is restarts
    monkeypatch.setattr(installer, "unit_started", lambda unit: None)
    assert not i.updated(JOBS, installer.EXECUTOR_FROM)


LOADED = """
import importlib, json, sys
from pathlib import Path
src = Path(sys.argv[1])
sys.path.insert(0, str(src))
importlib.import_module(sys.argv[2])
print(json.dumps(sorted({str(Path(m.__file__).relative_to(src.parent)) for m in list(sys.modules.values())
                         if getattr(m, "__file__", None) and Path(m.__file__).is_relative_to(src)})))
"""


@pytest.mark.parametrize("service", sorted(p.parent.name for p in (REPO / "src/services").glob("*/service.json")))
def test_the_ports_a_services_daemon_loads_are_those_its_manifest_says(service):
    """SVC-02: `runtime` and `storage`, held to the daemons."""
    data = json.loads((REPO / "src/services" / service / "service.json").read_text())
    done = subprocess.run([sys.executable, "-I", "-c", LOADED, str(REPO / "src"), f"services.{service}.host.daemon"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    for key, port in (("runtime", "src/orchestration/host/runtime.py"), ("storage", "src/orchestration/host/storage.py")):
        assert data.get(key, False) is (port in json.loads(done.stdout)), key


def test_JOB_03_what_the_job_executor_loads_is_what_an_update_restarts_it_for():
    """JOB-03: its unit's restart after an update is told by the folders it loads its own code from (not its jobs': each is a
    process that loads what is there as it starts)."""
    done = subprocess.run([sys.executable, "-I", "-c", LOADED, str(REPO / "src"), "interfaces.driver.host.executor"], capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    left = [f for f in json.loads(done.stdout) if not (f.endswith("/__init__.py") and f.count("/") == 2)
            and not any(f.startswith(folder + "/") for folder in installer.EXECUTOR_FROM)]
    assert not left, f"the executor loads files no update restarts it for: {left}"
    assert (REPO / installer.EXECUTOR_COMMAND).stat().st_mode & 0o100, "its unit runs it as it is"


def test_systemctl_reaches_the_users_manager_from_a_system_service(tmp_path, monkeypatch):
    """Run from a system service as the user (the web UI's install.sh), no XDG_RUNTIME_DIR is set:
    the runtime directory lingering keeps is used, one that is set kept, none made up."""
    runtime = f"/run/user/{installer.os.getuid()}"
    monkeypatch.setattr(installer.os.path, "isdir", lambda p: p == runtime)
    assert installer.user_bus({"A": "1"}) == {"A": "1", "XDG_RUNTIME_DIR": runtime}
    assert installer.user_bus({"XDG_RUNTIME_DIR": "/r"}) == {"XDG_RUNTIME_DIR": "/r"}
    monkeypatch.setattr(installer.os.path, "isdir", lambda p: False)
    assert installer.user_bus({}) == {}


def test_SVC_63_the_hourly_sweep_timer_runs_this_checkouts_run_sh_sweep_runs_enabled_and_started(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(installer, "systemctl", lambda *a: calls.append(a) or True)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)  # the units in the test's HOME, never a shared one
    i = install_of(tmp_path, monkeypatch, {})
    i.sweep_timer(True)
    service = (i.units / installer.SWEEP_SERVICE).read_text()
    timer = (i.units / installer.SWEEP_TIMER).read_text()
    assert f"ExecStart={tmp_path}/run.sh --sweep-runs" in service.splitlines() and "Type=oneshot" in service
    assert "OnCalendar=hourly" in timer and f"Unit={installer.SWEEP_SERVICE}" in timer and "WantedBy=timers.target" in timer
    assert ("--user", "enable", "--now", installer.SWEEP_TIMER) in calls
    calls.clear()
    i.sweep_timer(True)  # unchanged and active: nothing to do
    assert calls == [("--user", "is-active", "--quiet", installer.SWEEP_TIMER)]


def test_SVC_64_without_systemd_no_sweep_timer_and_the_sweep_by_hand_said(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(installer, "systemctl", lambda *a: pytest.fail(f"systemctl {a}"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    i = install_of(tmp_path, monkeypatch, {})
    i.sweep_timer(False)
    assert not (i.units / installer.SWEEP_TIMER).exists()
    assert "run.sh --sweep-runs" in capsys.readouterr().err
