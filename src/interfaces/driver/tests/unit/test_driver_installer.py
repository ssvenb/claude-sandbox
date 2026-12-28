"""src/interfaces/driver/host/installer.py: the drivers' manifests (driver.json) as install.sh and
install-host.sh take them, install.sh's arguments against the flags they declare, and what these
say about the stack (ARCHITECTURE.md, "The driver interface"). install.sh and install-host.sh running
it over a host of stand-ins are tests/test_install.py's."""
import json
import sys
from pathlib import Path

import pytest

from interfaces.driver.host import installer

WEB_LIKE = {
    "name": "w", "description": "a server",
    "flags": [{"name": "--listen", "value": "HOST", "help": "listen on HOST", "option": "web.address", "excludes": ["--behind"]},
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
    ({"flags": [{"name": "--b", "option": "address"}]}, "flags[0].option is not an option of the stack's"),
    ({"flags": [{"name": "--b", "excludes": ["x"]}]}, "flags[0].excludes is not a flag"),
    ({"flags": [{"name": "--b", "repeat": "yes"}]}, "flags[0].repeat is not true or false"),
    ({"launchers": [{"name": "x", "command": "a"}, {"name": "x", "command": "b"}]}, "the launcher x is declared twice"),
    ({"containers": []}, "containers is not an object"),
    ({"pages": "yes"}, "pages is not true or false"),
    ({"ordinaryWord": 1}, "ordinaryWord is not true or false"),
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


@pytest.mark.parametrize("flag", ["--yes", "--skip", "--env", "--no-launchers", "--help"])
def test_a_driver_may_not_declare_one_of_install_sh_s_own_flags(tmp_path, flag):
    """INST-60."""
    with pytest.raises(installer.Refused, match=f"drivers/a/driver.json declares the flag {flag}, which is install.sh's own"):
        drivers(tmp_path, a={"flags": [{"name": flag}]})


# --- install.sh's arguments (INST-26, INST-53, INST-55, INST-61, INST-62) ----------------------------

@pytest.fixture
def two(tmp_path):
    return drivers(tmp_path, w=WEB_LIKE, o={"flags": [{"name": "--other", "value": "X"}]}, bare=None)


def test_install_sh_s_own_arguments_and_the_drivers_flags(two):
    a = installer.parse(two, ["--yes", "--listen", "h", "--fast", "--other", "o", "--no-launchers", "--dev"])
    assert (a.yes, a.dev, a.launchers, a.skip) == (True, True, False, [])
    assert a.flags == {"w": {"--listen": ["h"], "--fast": ["1"]}, "o": {"--other": ["o"]}}
    assert installer.assignments(a) == "YES=1 DEV=1 LAUNCHERS=0 HELP=0\n"


def test_skip_names_a_driver(two):
    """INST-26."""
    assert installer.parse(two, ["--skip", "o", "--skip", "bare"]).skip == ["o", "bare"]


def test_skip_with_a_driver_that_is_not_there_is_refused_naming_those_there(two):
    """INST-53."""
    with pytest.raises(installer.Refused, match="--skip nope: no such driver; the drivers under drivers/ are: bare, o, w"):
        installer.parse(two, ["--skip", "nope"])


def test_a_skipped_drivers_flag_is_ignored_and_said(two):
    """INST-55."""
    a = installer.parse(two, ["--listen", "h", "--skip", "w", "--other", "o"])
    assert a.flags == {"o": {"--other": ["o"]}}
    assert a.ignored == ["--listen is the w driver's, which is skipped: ignored."]


@pytest.mark.parametrize("argv, says", [
    (["--nope"], "Unknown argument: --nope"),
    (["--listen"], "--listen needs HOST."),
    (["--skip"], "--skip needs a driver's name."),
    (["--project", "/x"], "Unknown argument: --project"), (["--group", "g"], "Unknown argument: --group"), (["--mount", "/x"], "Unknown argument: --mount"),
])
def test_an_argument_that_is_nobodys_is_a_usage_error(two, argv, says):
    """INST-61."""
    with pytest.raises(installer.Usage, match=says):
        installer.parse(two, argv)


@pytest.mark.parametrize("argv", [["--listen", "h", "--behind", "x"], ["--behind=x", "--listen=h"]])
def test_INST_61_flags_that_exclude_each_other_are_refused_naming_both(two, argv):
    with pytest.raises(installer.Refused, match="--listen and --behind|--behind and --listen"):
        installer.parse(two, argv)
    installer.parse(two, [*argv, "--skip", "w"])  # INST-55: ignored, both of them
    assert installer.parse(two, [*argv, "--help"]).help


def test_INST_161_the_flags_that_hold_are_kept_as_they_were_given(two):
    a = installer.parse(two, ["--listen", "old", "--name=a", "--yes", "--env", "MINE", "--fast", "--name", "b", "--skip", "o", "--other", "x", "--listen", "h"])
    assert sorted(a.holds) == [["--env", "MINE"], ["--listen", "h"], ["--name", "a"], ["--name", "b"], ["--skip", "o"]]


def test_INST_161_what_the_last_run_had_and_this_one_has_not_is_told():
    before = [["--listen", "h"], ["--level", "1"], ["--name", "a"], ["--name", "b"], ["--env", "A"]]
    repeated = {"--name", "--env"}
    assert installer.left_out(before, [["--level", "2"], ["--name", "b"]], repeated) == [["--listen", "h"], ["--name", "a"], ["--env", "A"]]
    assert installer.left_out(before, before, repeated) == [] == installer.left_out([], before, repeated)


def test_help_lists_every_drivers_flag_with_its_driver_and_help(two):
    """INST-62."""
    text = installer.flags_help(two)
    assert "--listen HOST" in text and "[w] listen on HOST" in text and "[w] a switch" in text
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
    assert installer.flag_env("--listen") == "DRIVER_FLAG_LISTEN"
    assert installer.flag_env("--also-named") == "DRIVER_FLAG_ALSO_NAMED"


class Completed:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode


def install_of(tmp_path, monkeypatch, *argv):
    """An Install over the checkout tmp_path, of install.sh's arguments `argv`."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return installer.Install(tmp_path, [], installer.parse([], list(argv)))


# --- the environment file (INST-88, INST-61, INST-140, USR-25) -------------------------------------------

def test_INST_88_the_environment_file_has_the_hosts_name_and_what_was_named_each_character_as_it_is(monkeypatch):
    monkeypatch.setattr(installer.socket, "gethostname", lambda: "box")
    odd = "a=b $HOME 'q' \udcff"
    env = {"SANDBOX_SETTINGS_DIR": "/s", "CLAUDE_SANDBOX_LOG": "debug", "ODD": odd, "EMPTY": "", "PATH": "/x"}
    assert installer.environment_text(["ODD", "EMPTY"], env) == f"SANDBOX_HOST_NAME=box\nCLAUDE_SANDBOX_LOG=debug\nODD={odd}\nEMPTY=\n"
    assert installer.environment_text([], {"CLAUDE_SANDBOX_LOG": "info", "HTTPS_PROXY": "http://localhost:1"}) == "SANDBOX_HOST_NAME=box\n"


@pytest.mark.parametrize("names, env, says", [
    (["NOPE"], {}, "--env NOPE: .* does not set it"), (["a b"], {"a b": "x"}, "--env a b: a variable's name"), (["X"], {"X": "1\nPATH=/evil"}, "X contains a line break"),
    (["Y"], {"Y": "/s\r"}, "Y contains a line break"), (["http_proxy"], {"http_proxy": "http://u:pw@127.0.0.1:1"}, "http_proxy names a proxy at 127.0.0.1:1")])
def test_what_no_environment_file_may_have_stops_the_install_naming_it(names, env, says):
    with pytest.raises(installer.Refused, match=says) as e:
        installer.environment_text(names, env)
    assert "pw" not in str(e.value) and "evil" not in str(e.value)


def test_INST_61_a_flag_takes_its_value_after_an_equals_sign_too(two):
    a = installer.parse(two, ["--env=A", "--env", "B", "--name=x=y", "--listen=h"])
    assert (a.env, a.flags) == (["A", "B"], {"w": {"--name": ["x=y"], "--listen": ["h"]}})
    with pytest.raises(installer.Usage, match="Unknown argument: --yes=1"):
        installer.parse(two, ["--yes=1"])


# --- the stack (STK-06, STK-09, STK-28) ------------------------------------------------------------------

@pytest.fixture
def stack(monkeypatch, tmp_path):
    """An install with its own programs stood in for, each a call of `.calls`: the last part of its path, its arguments and its input; `.fails` those that fail."""
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    i = install_of(tmp_path, monkeypatch, "--env", "MINE")
    monkeypatch.setenv("MINE", "x")
    i.calls, i.fails, i.runs, i.told, i.last, i.options = [], set(), True, {}, [], {"without": [], "a-driver": {"port": 1}, "flags": [["--env", "MINE"]], "images": {}, "authorities": "x"}

    def run(argv, **how):
        name, args = Path(argv[2]).name, argv[3:]
        assert argv[1] == "-I" and argv[0] == sys.executable and args.pop() == str(i.root)
        i.calls.append(("program", name, *args))
        i.told[(name, *args)] = how
        return Completed(json.dumps({"options": i.options, "flags": i.last}) if args == ["options"] else "", 1 if i.calls[-1][1:] in i.fails else 0)
    monkeypatch.setattr(installer.subprocess, "run", run)
    monkeypatch.setattr(installer.Install, "systemd", lambda self: i.runs)
    return i


ALL = [("stack.py", "check"), ("stack.py", "options"), ("stack.py", "build"), ("stack.py", "up"), ("stack.py", "ready")]
OPTIONS, BUILD, UP = ALL[1:4]


def test_STK_06_STK_28_the_stack_is_brought_up_by_the_options_worked_out_before_anything_changed(stack):
    stack.run()
    assert [c[1:] for c in stack.calls] == ALL
    assert json.loads(stack.told[OPTIONS]["input"]) == {"without": [], "given": {}, "flags": [["--env", "MINE"]]}
    options = json.loads(stack.told[UP]["input"])
    assert {name: options[name] for name in stack.options} == stack.options and set(options) == {*stack.options, "environment"}
    assert options["environment"].startswith("SANDBOX_HOST_NAME=") and options["environment"].endswith("\nMINE=x\n")


def test_a_value_with_what_python_alone_takes_for_a_line_break_is_handed_over_whole(stack, monkeypatch):
    """Regression: only a line feed ends a line of the environment file; the install ended with a traceback at a form feed or a line separator in a value."""
    monkeypatch.setenv("ODD", odd := "a\x0cb\u2028c\x85d\x1ce")
    stack.args.env = ["ODD"]
    stack.run()
    assert f"ODD={odd}\n" in json.loads(stack.told[UP]["input"])["environment"]


@pytest.mark.parametrize("failing", ALL)
def test_STK_09_a_step_that_fails_ends_the_install(stack, failing):
    stack.fails = {failing}
    with pytest.raises(installer.Stopped):
        stack.run()
    assert stack.calls[-1] == ("program", *failing)


def test_INST_26_STK_39_a_clones_images_are_built_by_which_drivers_are_left_out(stack):
    stack.args.skip = ["a-driver"]
    stack.run()
    assert json.loads(stack.told[BUILD]["input"]) == {"without": ["a-driver"]}


def test_STK_05_out_of_the_archive_nothing_is_built_and_roots_program_is_told_the_images(stack):
    stack.options["images"] = {"i": "sha256:" + "0" * 64}
    stack.run()
    assert [c[1:] for c in stack.calls] == [one for one in ALL if one != BUILD] and json.loads(stack.told[UP]["input"])["images"] == stack.options["images"]


def test_the_drivers_flags_are_handed_over_by_the_option_each_becomes(stack, two):
    stack.args = installer.parse(two, ["--listen", "h", "--name", "a", "--name", "b", "--fast", "--skip", "o"])
    stack.drivers = [d for d in two if d.name == "w"]
    assert stack.given() == {"web.address": {"flag": "--listen", "values": ["h"]}, "web.names": {"flag": "--name", "values": ["a", "b"]}}


def test_INST_161_a_line_for_each_flag_left_out_once_the_stack_is_up(stack, capsys):
    stack.last = [["--env", "MINE"], ["--env", "GONE"], ["--listen", "h"]]
    stack.fails = {UP}
    with pytest.raises(installer.Stopped):
        stack.run()
    assert "again" not in capsys.readouterr().out
    stack.fails = set()
    stack.run()
    said = [ln for ln in capsys.readouterr().out.splitlines() if "again" in ln]
    assert len(said) == 2 and "--env GONE" in said[0] and "--listen h" in said[1]


def test_SVC_05_without_systemd_none_of_the_installs_programs_for_the_stack_runs(stack, capsys):
    stack.runs = False
    stack.run()
    assert stack.calls == [] and "no run will start without them" in capsys.readouterr().err
