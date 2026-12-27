"""src/interfaces/driver/host/installer.py: the drivers' manifests (driver.json) as install.sh and
install-host.sh take them, install.sh's arguments against the flags they declare, and what these
say about the stack (ARCHITECTURE.md, "The driver interface"). install.sh and install-host.sh running
it over a host of stand-ins are tests/test_install.py's."""
import hashlib
import hmac
import json
import sys
from pathlib import Path

import pytest

from interfaces.driver.host import installer

WEB_LIKE = {
    "name": "w", "description": "a server",
    "flags": [{"name": "--bind", "value": "HOST", "help": "listen on HOST", "option": "web.address", "excludes": ["--behind"]},
              {"name": "--fast", "help": "a switch"},
              {"name": "--behind", "value": "HOST", "option": "web.sign_in.host"}, {"name": "--name", "value": "NAME", "option": "web.names", "repeat": True}],
    "launchers": [{"name": "w", "command": "serve.sh"}],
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
    assert installer.check("d.json", {}) == {"name": "", "description": "", "launchers": [], "flags": []}
    assert installer.check("d.json", WEB_LIKE)["flags"][1] == {"name": "--fast", "value": None, "help": "a switch", "option": None, "excludes": [], "repeat": False}


@pytest.mark.parametrize("manifest, says", [
    ([], "the manifest is not an object"),
    ({"hooks": []}, "the manifest has no key hooks"),
    ({"launchers": {}}, "launchers is not a list"),
    ({"launchers": [{"name": "x"}]}, "launchers[0] lacks command"),
    ({"launchers": [{"name": "x y", "command": "a"}]}, "launchers[0].name is not a command's name"),
    ({"launchers": [{"name": "x", "command": "/bin/sh"}]}, "launchers[0].command is not a path relative to"),
    ({"units": []}, "the manifest has no key units"),
    ({"flags": [{"name": "bind"}]}, "flags[0].name is not a flag"),
    ({"flags": [{"name": "--b", "value": ""}]}, "flags[0].value is empty"),
    ({"flags": [{"name": "--b", "option": "web"}]}, "flags[0].option is not an option of the stack's"),
    ({"flags": [{"name": "--b", "excludes": ["x"]}]}, "flags[0].excludes is not a flag"),
    ({"flags": [{"name": "--b", "repeat": "yes"}]}, "flags[0].repeat is not true or false"),
    ({"launchers": [{"name": "x", "command": "a"}, {"name": "x", "command": "b"}]}, "the launcher x is declared twice"),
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
    assert a.flags == {"w": {"--bind": ["h"], "--fast": ["1"]}, "o": {"--other": ["o"]}}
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
    assert a.flags == {"o": {"--other": ["o"]}}
    assert a.ignored == ["--bind is the w driver's, which is skipped: ignored."]


@pytest.mark.parametrize("argv, says", [
    (["--nope"], "Unknown argument: --nope"),
    (["--bind"], "--bind needs HOST."),
    (["--skip"], "--skip needs a driver's name."),
    (["--group"], "--group needs a project group's name."),
])
def test_an_argument_that_is_nobodys_is_a_usage_error(two, argv, says):
    """INST-61."""
    with pytest.raises(installer.Usage, match=says):
        installer.parse(two, argv)


@pytest.mark.parametrize("argv", [["--bind", "h", "--behind", "x"], ["--behind=x", "--bind=h"]])
def test_INST_61_flags_that_exclude_each_other_are_refused_naming_both(two, argv):
    with pytest.raises(installer.Refused, match="--bind and --behind|--behind and --bind"):
        installer.parse(two, argv)
    installer.parse(two, [*argv, "--skip", "w"])  # INST-55: ignored, both of them
    assert installer.parse(two, [*argv, "--help"]).help


def test_INST_161_the_flags_that_hold_are_kept_as_they_were_given(two):
    a = installer.parse(two, ["--bind", "old", "--name=a", "--yes", "--env", "MINE", "--mount=/a b", "--fast", "--name", "b", "--skip", "o", "--other", "x", "--bind", "h"])
    assert sorted(a.holds) == [["--bind", "h"], ["--env", "MINE"], ["--mount", "/a b"], ["--name", "a"], ["--name", "b"], ["--skip", "o"]]


def test_INST_161_what_the_last_run_had_and_this_one_has_not_is_told():
    before = [["--bind", "h"], ["--port", "1"], ["--name", "a"], ["--name", "b"], ["--env", "A"]]
    repeated = {"--name", "--env"}
    assert installer.left_out(before, [["--port", "2"], ["--name", "b"]], repeated) == [["--bind", "h"], ["--name", "a"], ["--env", "A"]]
    assert installer.left_out(before, before, repeated) == [] == installer.left_out([], before, repeated)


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


# --- a driver's hook (INST-66) ----------------------------------------------

def test_a_flag_reaches_the_hook_as_its_variable():
    assert installer.flag_env("--bind") == "DRIVER_FLAG_BIND"
    assert installer.flag_env("--allow-host") == "DRIVER_FLAG_ALLOW_HOST"


# --- the sandbox's services (SVC-29) ---------------------------------------------------

class Completed:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode


def install_of(tmp_path, monkeypatch, *argv):
    """An Install over the checkout tmp_path, of install.sh's arguments `argv`."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return installer.Install(tmp_path, [], installer.parse([], list(argv)))


def token(identity, key):
    return f"{identity}.{hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()}"


def test_the_service_key_is_32_random_bytes_for_the_user_alone_and_kept(tmp_path, monkeypatch):
    """SVC-29."""
    i = install_of(tmp_path, monkeypatch)
    i.service_key()
    key = tmp_path / "home/.local/state/claude-sandbox/service.key"
    first = key.read_bytes()
    assert len(first) == 32 and oct(key.stat().st_mode)[-3:] == "600"
    i.service_key()
    assert key.read_bytes() == first


def test_SEC_99_the_drivers_and_the_executors_tokens_lie_beside_the_key_each_the_users_alone(tmp_path, monkeypatch, capsys):
    """SEC-99, SEC-100: written with a new key, kept as they are by the next install; one that is another key's, a link, or
    open to others is written anew, the link's target untouched."""
    i = install_of(tmp_path, monkeypatch)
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
    i = install_of(tmp_path, monkeypatch)
    state = tmp_path / "home/.local/state/claude-sandbox"
    state.mkdir(parents=True)
    (state / "service.key").symlink_to(state / "nowhere")
    i.service_key()
    assert "service.key cannot be read" in capsys.readouterr().err and not list(state.glob("*.token"))


# --- the environment file (INST-88, INST-61, INST-140, USR-25) -------------------------------------------

def test_INST_88_the_environment_file_has_the_hosts_name_and_what_was_named_each_character_as_it_is(monkeypatch):
    monkeypatch.setattr(installer.socket, "gethostname", lambda: "box")
    odd = "a=b $HOME 'q' \udcff"
    env = {"SANDBOX_SETTINGS_DIR": "/s", "CLAUDE_SANDBOX_LOG": "debug", "ODD": odd, "EMPTY": "", "PATH": "/x"}
    assert installer.environment_text(["ODD", "EMPTY"], env) == f"SANDBOX_HOST_NAME=box\nSANDBOX_SETTINGS_DIR=/s\nCLAUDE_SANDBOX_LOG=debug\nODD={odd}\nEMPTY=\n"
    assert installer.environment_text([], {"CLAUDE_SANDBOX_LOG": "info", "HTTPS_PROXY": "http://localhost:1"}) == "SANDBOX_HOST_NAME=box\n"


@pytest.mark.parametrize("names, env, says", [
    (["NOPE"], {}, "--env NOPE: .* does not set it"), (["a b"], {"a b": "x"}, "--env a b: a variable's name"), (["X"], {"X": "1\nPATH=/evil"}, "X contains a line break"),
    ([], {"SANDBOX_SETTINGS_DIR": "/s\r"}, "SANDBOX_SETTINGS_DIR contains a line break"), (["http_proxy"], {"http_proxy": "http://u:pw@127.0.0.1:1"}, "http_proxy names a proxy at 127.0.0.1:1")])
def test_what_no_environment_file_may_have_stops_the_install_naming_it(names, env, says):
    with pytest.raises(installer.Refused, match=says) as e:
        installer.environment_text(names, env)
    assert "pw" not in str(e.value) and "evil" not in str(e.value)


def test_INST_61_a_flag_takes_its_value_after_an_equals_sign_too(two):
    a = installer.parse(two, ["--env=A", "--env", "B", "--mount=/x=y", "--bind=h"])
    assert (a.env, a.mounts, a.flags) == (["A", "B"], ["/x=y"], {"w": {"--bind": ["h"]}})
    with pytest.raises(installer.Usage, match="Unknown argument: --yes=1"):
        installer.parse(two, ["--yes=1"])


# --- the stack (STK-06, STK-09, STK-28) ------------------------------------------------------------------

MOUNTS = [{"path": "/s", "source": "/s", "write": True, "named": False, "inside": False}, {"path": "/r", "source": "/else", "write": False, "named": True, "inside": False},
          {"path": "/s/sub", "source": "/s/sub", "write": False, "named": False, "inside": True}]


@pytest.fixture
def stack(monkeypatch, tmp_path):
    """An install with its own programs stood in for, each a call of `.calls`: the last part of its path, its arguments and its input; `.fails` those that fail."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    i = install_of(tmp_path, monkeypatch, "--mount", "/r")
    i.calls, i.fails, i.runs, i.told, i.last, i.options = [], set(), True, {}, [], {"without": [], "web": {"port": 1}, "flags": [["--mount", "/r"]]}

    def run(argv, **how):
        name, args = Path(argv[2]).name, argv[3:]
        assert argv[1] == "-I" and Path(argv[0]) == (tmp_path / ".venv/bin/python" if name == "mounted.py" else Path(sys.executable))
        if name != "mounted.py":
            assert args.pop() == str(i.root)
        i.calls.append(("program", name, *args))
        i.told[(name, *args)] = how
        return Completed("candidates" if name == "mounted.py" else json.dumps(MOUNTS) if args == ["fit"] else json.dumps({"options": i.options, "flags": i.last}) if args == ["options"] else "", 1 if i.calls[-1][1:] in i.fails else 0)
    monkeypatch.setattr(installer.subprocess, "run", run)
    monkeypatch.setattr(installer.Install, "lingering", lambda self: None)
    monkeypatch.setattr(installer.Install, "systemd", lambda self: i.runs)
    monkeypatch.setattr(installer.Install, "service_key", lambda self: None)
    return i


ALL = [("stack.py", "check"), ("stack.py", "options"), ("mounted.py", "/r"), ("stack.py", "fit"), ("stack.py", "build"), ("stack.py", "build-web-server"), ("stack.py", "up"), ("stack.py", "ready")]
OPTIONS, MOUNTED, FIT, UP = ALL[1], ALL[2], ALL[3], ALL[6]


def test_STK_06_STK_28_the_stack_is_brought_up_by_the_options_worked_out_before_anything_changed(stack, capsys, monkeypatch):
    monkeypatch.setenv("NOT_NAMED", "1")
    stack.run()
    assert [c[1:] for c in stack.calls] == ALL
    env = stack.told[MOUNTED]["env"]
    assert "NOT_NAMED" not in env and env["SANDBOX_HOST_NAME"] and stack.told[FIT]["input"] == "candidates"
    assert json.loads(stack.told[OPTIONS]["input"]) == {"without": [], "given": {}, "flags": [["--mount", "/r"]]}
    options = json.loads(stack.told[UP]["input"])
    assert {name: options[name] for name in stack.options} == stack.options and set(options) == {*stack.options, "mounts", "environment"}
    assert options["mounts"] == MOUNTS and options["environment"].startswith("SANDBOX_HOST_NAME=")
    said = capsys.readouterr().out
    assert "/s (read and written)" in said and "/r (read alone, a link to /else)" in said and "/s/sub" not in said


def test_a_value_with_what_python_alone_takes_for_a_line_break_reaches_the_executors_environment_whole(stack, monkeypatch):
    """Regression: only a line feed ends a line of the environment file; the install ended with a traceback at a form feed or a line separator in a value."""
    monkeypatch.setenv("ODD", odd := "a\x0cb\u2028c\x85d\x1ce")
    stack.args.env = ["ODD"]
    stack.run()
    assert stack.told[MOUNTED]["env"]["ODD"] == odd and f"ODD={odd}\n" in json.loads(stack.told[UP]["input"])["environment"]


@pytest.mark.parametrize("failing", ALL)
def test_STK_09_a_step_that_fails_ends_the_install(stack, failing):
    stack.fails = {failing}
    with pytest.raises(installer.Stopped):
        stack.run()
    assert stack.calls[-1] == ("program", *failing)


def test_INST_26_without_the_option_web_no_image_of_the_web_servers_is_built(stack):
    del stack.options["web"]
    stack.run()
    assert ("program", "stack.py", "build-web-server") not in stack.calls and "web" not in json.loads(stack.told[UP]["input"])


def test_the_drivers_flags_are_handed_over_by_the_option_each_becomes(stack, two):
    stack.args = installer.parse(two, ["--bind", "h", "--name", "a", "--name", "b", "--fast", "--skip", "o"])
    stack.drivers = [d for d in two if d.name == "w"]
    assert stack.given() == {"web.address": {"flag": "--bind", "values": ["h"]}, "web.names": {"flag": "--name", "values": ["a", "b"]}}


def test_INST_161_a_line_for_each_flag_left_out_once_the_stack_is_up(stack, capsys):
    stack.last = [["--mount", "/r"], ["--mount", "/gone"], ["--bind", "h"]]
    stack.fails = {UP}
    with pytest.raises(installer.Stopped):
        stack.run()
    assert "again" not in capsys.readouterr().out
    stack.fails = set()
    stack.run()
    said = [ln for ln in capsys.readouterr().out.splitlines() if "again" in ln]
    assert len(said) == 2 and "--mount /gone" in said[0] and "--bind h" in said[1]


def test_SVC_05_without_systemd_none_of_the_installs_programs_for_the_stack_runs(stack, capsys):
    stack.runs = False
    stack.run()
    assert stack.calls == [] and "no run will start without them" in capsys.readouterr().err


@pytest.mark.parametrize("said, on", [("Linger=yes\n", True), ("Linger=no\n", False), ("", False)])
def test_lingering_off_stops_the_install_naming_enable_linger(tmp_path, monkeypatch, said, on):
    """SVC-04."""
    i = install_of(tmp_path, monkeypatch)
    i.user = "me"
    monkeypatch.setattr(installer.subprocess, "run", lambda *a, **k: Completed(said))
    if on:
        i.lingering()
    else:
        with pytest.raises(installer.Refused, match="sudo loginctl enable-linger me"):
            i.lingering()
