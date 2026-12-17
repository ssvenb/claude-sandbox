"""src/interfaces/driver/host/installer.py: the drivers' manifests (driver.json) as install.sh and
install-host.sh take them, install.sh's arguments against the flags they declare, and the units the
core writes for them (ARCHITECTURE.md, "Anatomy of a driver"). install.sh and install-host.sh running
it over a host of stand-ins are tests/test_install.py's."""
import json
import sys
from pathlib import Path

import pytest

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
    assert m["units"] == [{"name": "u.service", "description": "u.service", "command": "serve.sh", "after": [], "system": False}]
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
    ({"units": [{"name": "u.service", "command": "a", "system": "yes"}]}, "units[0].system is not true or false"),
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
    assert "❌ --skip nope" in capsys.readouterr().err


# --- the units the core writes (INST-66, INST-69, INST-83) ----------------------------------------------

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


def test_a_system_unit_runs_as_the_user_and_takes_only_name_description_command_and_after():
    """INST-83."""
    unit = installer.check("d", {"units": [{"name": "o.service", "description": "100% o", "command": "serve.sh",
                                            "after": ["a.service"], "system": True}]})["units"][0]
    text = installer.system_unit(unit, "/home/svc/my checkout/drivers/o/serve.sh", "svc", "/home/svc/.local/bin:/usr/bin")
    assert text == ("# install-host.sh's: 100% o, as svc.\n[Unit]\nDescription=100%% o, as svc\nAfter=a.service\n\n"
                    '[Service]\nUser=svc\nExecStart="/home/svc/my checkout/drivers/o/serve.sh"\n'
                    'Environment="PATH=/home/svc/.local/bin:/usr/bin"\n'
                    "Restart=on-failure\nRestartSec=5\n\n"
                    "[Install]\nWantedBy=multi-user.target\n")


def test_a_system_unit_gets_its_path_character_for_character():
    """INST-84: NAME's ~/.local/bin with a `$` in it reaches the unit as it is; ExecStart= keeps `$$`."""
    unit = installer.check("d", {"units": [{"name": "o.service", "command": "serve.sh", "system": True}]})["units"][0]
    path = "/home/a$b/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    text = installer.system_unit(unit, "/home/a$b/c/drivers/o/serve.sh", "svc", path)
    assert f'Environment="PATH={path}"\n' in text
    assert 'ExecStart="/home/a$$b/c/drivers/o/serve.sh"\n' in text


@pytest.mark.parametrize("command", ["/c\nExecStartPre=+/bin/sh -c evil\n/serve.sh", "/c\r/serve.sh", "/c\x00/serve.sh"])
def test_a_system_unit_is_not_written_with_a_command_that_would_add_lines_to_it(command):
    """INST-83: the command is in DIR, which NAME controls; the unit is root's."""
    unit = installer.check("d", {"units": [{"name": "o.service", "command": "serve.sh", "system": True}]})["units"][0]
    with pytest.raises(installer.Refused, match="control character"):
        installer.system_unit(unit, command, "svc", "/usr/bin")


def test_install_host_refuses_a_checkout_with_a_control_character(tmp_path):
    """INST-83."""
    found = drivers(tmp_path / "root", o={"units": [{"name": "o.service", "command": "serve.sh", "system": True}]})
    checkout = tmp_path / "c\nExecStartPre=+x"
    (checkout / "drivers/o").mkdir(parents=True)
    (checkout / "drivers/o/serve.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/o/serve.sh").chmod(0o755)
    with pytest.raises(installer.Refused, match="--checkout: .*control character"):
        installer.system_units(found, checkout)


@pytest.mark.parametrize("checkout", ["checkout", "+checkout", "!checkout", "./checkout", ""])
def test_install_host_refuses_a_checkout_that_is_not_absolute(tmp_path, monkeypatch, checkout):
    """INST-85: checked where the units' commands are built, before any unit is written, even with a
    checkout that has the command (relative to the current directory)."""
    found = drivers(tmp_path / "root", o={"units": [{"name": "o.service", "command": "serve.sh", "system": True}]})
    monkeypatch.chdir(tmp_path)
    (tmp_path / checkout / "drivers/o").mkdir(parents=True, exist_ok=True)
    (tmp_path / checkout / "drivers/o/serve.sh").write_text("#!/bin/sh\n")
    (tmp_path / checkout / "drivers/o/serve.sh").chmod(0o755)
    with pytest.raises(installer.Refused, match="--checkout .*: not an absolute path"):
        installer.system_units(found, Path(checkout))


def test_install_host_writes_no_system_unit_for_a_checkout_that_is_not_absolute(tmp_path, monkeypatch, capsys):
    """INST-85: installer.py's system-unit operation, as install-host.sh calls it, refuses and prints no unit."""
    root = tmp_path / "root"
    drivers(root, o={"units": [{"name": "o.service", "command": "serve.sh", "system": True}]})
    monkeypatch.chdir(tmp_path)
    (tmp_path / "+c/drivers/o").mkdir(parents=True)
    (tmp_path / "+c/drivers/o/serve.sh").write_text("#!/bin/sh\n")
    (tmp_path / "+c/drivers/o/serve.sh").chmod(0o755)
    assert installer.main(["system-unit", str(root), "o.service", "+c", "svc", "/usr/bin"]) == 1
    out, err = capsys.readouterr()
    assert out == "" and "not an absolute path" in err


def test_install_host_takes_the_system_units_and_their_commands_in_the_checkout(tmp_path):
    """INST-77, INST-78."""
    found = drivers(tmp_path / "root", o={"units": [{"name": "o.service", "command": "serve.sh", "system": True},
                                                    {"name": "p.service", "command": "p.sh"}]})
    checkout = tmp_path / "checkout"
    with pytest.raises(installer.Refused, match="no claude-sandbox checkout with o.service's command .no drivers/o/serve.sh"):
        installer.system_units(found, checkout)
    (checkout / "drivers/o").mkdir(parents=True)
    (checkout / "drivers/o/serve.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/o/serve.sh").chmod(0o755)
    assert [(u["name"], c) for _, u, c in installer.system_units(found, checkout)] == [
        ("o.service", f"{checkout}/drivers/o/serve.sh")]


def test_install_host_finds_its_system_units_whose_driver_no_longer_marks_them_system(tmp_path):
    """INST-143: o.service, registered by install-host.sh, its driver no longer marking it `system`; p.service
    still marked; q.service a file not install-host.sh's; r.service a link: only o.service is stale."""
    found = drivers(tmp_path / "root", o={"units": [{"name": "o.service", "command": "serve.sh"},
                                                    {"name": "p.service", "command": "p.sh", "system": True},
                                                    {"name": "q.service", "command": "q.sh"},
                                                    {"name": "r.service", "command": "r.sh"}]})
    units = tmp_path / "units"
    units.mkdir()
    for name in ("o.service", "p.service"):
        (units / name).write_text("# install-host.sh's: something, as svc.\n[Unit]\n")
    (units / "q.service").write_text("[Unit]\n")
    (units / "r.service").symlink_to(units / "o.service")
    assert installer.stale_system_units(found, units) == ["o.service"]
    assert installer.stale_system_units(found, tmp_path / "none") == []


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


def test_the_polkit_rule_lets_the_user_restart_exactly_its_system_units():
    """INST-96, INST-97: the verb restart alone, of the units named, for the user named, quoted as JSON."""
    text = installer.polkit_rule("svc", ["a.service", 'b"c.service'])
    assert text.startswith("// install-host.sh's:")
    assert 'action.id == "org.freedesktop.systemd1.manage-units"' in text
    assert 'subject.user == "svc"' in text and 'action.lookup("verb") == "restart"' in text
    assert '["a.service", "b\\"c.service"].indexOf(action.lookup("unit")) >= 0' in text
    assert "polkit.Result.YES" in text and text.count("action.lookup(\"verb\")") == 1


def test_install_host_s_polkit_rule_names_the_units_it_registers(tmp_path, capsys):
    """INST-96: installer.py's polkit-rule operation, as install-host.sh calls it."""
    root = tmp_path / "root"
    drivers(root, o={"units": [{"name": "o.service", "command": "serve.sh", "system": True},
                               {"name": "u.service", "command": "serve.sh"}]})
    assert installer.main(["polkit-rule", str(root), "svc"]) == 0
    out = capsys.readouterr().out
    assert '["o.service"]' in out and "u.service" not in out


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


def test_the_services_manifests_are_read_and_checked(tmp_path, monkeypatch):
    """SVC-02: {name, description, command}, the command a path in the service's folder."""
    i = install_of(tmp_path, monkeypatch, {"credentials": {"name": "c.service", "description": "d", "command": "host/daemon.py"}})
    assert i.service_manifests() == [("credentials", {"name": "c.service", "description": "d", "command": "host/daemon.py"})]
    for bad in ({"name": "c", "description": "d", "command": "x"}, {"name": "c.service", "command": "x"},
                {"name": "c.service", "description": "d", "command": "../x"}, {"name": "c.service", "description": "d", "command": "x", "more": 1}):
        (tmp_path / "src/services/credentials/service.json").write_text(json.dumps(bad))
        with pytest.raises(installer.Refused, match="service.json"):
            i.service_manifests()


def test_a_services_manifest_may_say_it_runs_jobs_and_names_no_job_command(tmp_path, monkeypatch):
    """POLL-31, rule 7: `jobs` (true or false) says a service runs jobs with no run to hand it their
    command; a path (the old `job`) is no key of a service's manifest."""
    poll = {"name": "p.service", "description": "d", "command": "host/daemon.py", "jobs": True}
    i = install_of(tmp_path, monkeypatch, {"poll": poll})
    assert i.service_manifests() == [("poll", poll)]
    for bad in ({**poll, "jobs": "yes"}, {**poll, "job": "src/interfaces/driver/host/views.py job"}):
        (tmp_path / "src/services/poll/service.json").write_text(json.dumps(bad))
        with pytest.raises(installer.Refused, match="service.json"):
            i.service_manifests()


def test_a_service_that_runs_jobs_is_given_the_driver_interfaces_job_command_on_its_units_command_line(tmp_path):
    """POLL-31, SVC-41, rule 35: layer 5 names the job command: the unit's command, then the checkout's
    views.py job, run by the checkout's Python environment where it has one, else by this Python."""
    poll = {"name": "p.service", "description": "d", "command": "host/daemon.py", "jobs": True}
    job = [sys.executable, "-I", str(tmp_path / "src/interfaces/driver/host/views.py"), "job"]
    assert installer.service_command(tmp_path, "poll", poll) == [str(tmp_path / "src/services/poll/host/daemon.py"), *job]
    assert installer.service_command(tmp_path, "data", {**poll, "jobs": False}) == [str(tmp_path / "src/services/data/host/daemon.py")]
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").symlink_to(sys.executable)
    assert installer.job_command(tmp_path)[0] == str(tmp_path / ".venv/bin/python")
    (tmp_path / "src/services/poll").mkdir(parents=True)
    (tmp_path / "src/services/poll/service.json").write_text(json.dumps(poll))
    assert installer.unit_command(tmp_path, "poll")[-2:] == [str(tmp_path / "src/interfaces/driver/host/views.py"), "job"]
    unit = installer.user_unit({**poll, "after": []}, "/c/daemon.py", "/bin", ["/py", "-I", "/c/views.py", "job"])
    assert "ExecStart=/c/daemon.py /py -I /c/views.py job\n" in unit


def test_the_service_key_is_32_random_bytes_for_the_user_alone_and_kept(tmp_path, monkeypatch):
    """SVC-29."""
    i = install_of(tmp_path, monkeypatch, {})
    i.service_key()
    key = tmp_path / "home/.local/state/claude-sandbox/service.key"
    first = key.read_bytes()
    assert len(first) == 32 and oct(key.stat().st_mode)[-3:] == "600"
    i.service_key()
    assert key.read_bytes() == first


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


def test_a_running_daemon_is_updated_when_its_or_the_interfaces_files_are_newer_than_its_start(tmp_path, monkeypatch):
    """SVC-06."""
    import os
    i = install_of(tmp_path, monkeypatch, {"credentials": {"name": "c.service", "description": "d", "command": "x"}})
    (tmp_path / "src/services/interface").mkdir()
    code = tmp_path / "src/services/interface/wire.py"
    code.write_text("")
    os.utime(code, (1000, 1000))
    os.utime(tmp_path / "src/services/credentials/service.json", (1000, 1000))
    monkeypatch.setattr(installer, "unit_started", lambda unit: 2000.0)
    assert not i.updated("credentials", "c.service")
    os.utime(code, (3000, 3000))
    assert i.updated("credentials", "c.service")
    monkeypatch.setattr(installer, "unit_started", lambda unit: None)
    assert not i.updated("credentials", "c.service")
