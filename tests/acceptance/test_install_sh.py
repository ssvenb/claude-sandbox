"""install.sh, through its command line (REQUIREMENTS.md › Installation and running › install.sh;
SECURITY.md › Installation and running › install.sh): run as the user, over a host of stand-ins
(conftest.py), with this repository's drivers."""
import json
import os
import re
import stat
import tomllib

import pytest
from support.harness import REPO

from acceptance.installers import ME, calls, changes, drivers_units, file_hosts

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")

HOST_HINT = f"run: sudo {REPO}/install-host.sh --user {ME}"
ADDRESS = "0.0.0.0"  # for `--bind`: one that every host has (STK-32)


def home_state(host):
    """What is in HOME: each path's content (a link's target) and mode."""
    found = {}
    for p in sorted(host.home.rglob("*")) if host.home.exists() else []:
        found[str(p)] = (os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None,
                         stat.S_IMODE(p.lstat().st_mode))
    return found


def ready(host):
    """A host with what install.sh needs: a systemd user session, root's part and the stack,
    git (a checkout's origin) and jq for real."""
    host.session()
    host.stub("jq", 'exec /usr/bin/jq "$@"\n')
    host.stub("git", 'echo https://github.com/o/app.git\n')


# --- INST-19, INST-20 ------------------------------------------------------------------------------

def test_inst_19_install_sh_installs_the_environment_and_every_driver(host):
    """INST-19: as NAME, without root: the Python environment, and every driver under drivers/
    (cli, orchestrator, web): the launcher one of them has, and no unit; the others are containers (INST-57, STK-30: test_web_options.py)."""
    ready(host)
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert [c for c in calls(done, "uv sync") if f"--project {REPO}" in c]
    assert sorted(p.name for p in host.bin().iterdir()) == ["claude-sandbox"]
    assert drivers_units(host.user_units()) == [] and "stack.up" in host.stack.ops()


def test_inst_20_install_sh_installs_nothing_machine_wide(host):
    """INST-20: nothing but the user's own: no sudo, no package manager, no system unit or system
    systemd call, nothing written outside HOME (the units, daemon.json, the broker)."""
    ready(host)
    host.cache("2GB")
    host.without("sysbox-runc")
    before = file_hosts(host)
    done = host.install("--dev", "--group", "work", "--project", host.tmp)
    assert done.returncode == 0, done.stdout + done.stderr
    assert [c for c in changes(done) if not c.startswith("systemctl --user")] == []
    assert calls(done, "sudo", "apt-get", "dpkg", "curl") == []
    assert file_hosts(host) == before


def test_SVC_86_INST_08_the_environment_is_made_with_a_python_of_3_13_or_later(host):
    """SVC-86, INST-08: whatever python3 the host has, install.sh has uv make the environment with a Python that has
    what the services' wire needs, 3.13 or later, which uv fetches where the host has none: uv is told so in its call
    (`--python`) or by the project it syncs (requires-python, .python-version)."""
    ready(host)
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    [sync] = [c for c in calls(done, "uv sync") if f"--project {REPO}" in c]
    asked = re.findall(r"--python[ =]>?=?(\d+)\.(\d+)", sync)
    needs = re.findall(r">=\s*(\d+)\.(\d+)", tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["requires-python"])
    pinned = re.findall(r"(\d+)\.(\d+)", (REPO / ".python-version").read_text()) if (REPO / ".python-version").exists() else []
    versions = [tuple(map(int, v)) for v in (*asked, *needs, *pinned)]
    assert max(versions, default=(0, 0)) >= (3, 13), f"SVC-86: uv may make the environment with a Python older than 3.13: {sync}, requires-python {needs}"


# --- INST-21 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("missing", [["git"], ["jq"], ["curl"], ["docker"], ["python3"], ["jq", "docker"]])
def test_inst_21_a_missing_host_tool_stops_install_sh_naming_it_and_install_host(host, missing):
    """INST-21: git, jq, curl, docker or python3 missing: an error naming each, exit status 1, with
    `run: sudo DIR/install-host.sh --user NAME`, DIR the checkout's absolute path, NAME the user
    running install.sh."""
    ready(host)
    host.without(*missing)
    done = host.install()
    assert done.returncode == 1
    first = done.stderr.index("Missing:")
    named = done.stderr[first:].splitlines()[0]
    assert all(tool in named for tool in missing), named
    assert HOST_HINT in done.stderr
    assert calls(done, "sudo", "uv") == [] and not (host.home / ".config/claude-sandbox/environment").exists()


# --- INST-25, INST-107 -----------------------------------------------------------------------------

def test_inst_25_inst_107_a_second_run_changes_nothing_the_first_set_up_and_exits_0(host):
    """INST-25, INST-107: every driver, --dev, a project and its group, --bind: run again with the
    same arguments and environment, nothing in HOME differs, no image is built, the stack is handed the
    same options, and the run exits 0."""
    ready(host)
    (app := host.tmp / "app").mkdir()
    args = ("--dev", "--group", "work", "--project", app, "--bind", ADDRESS)
    first = host.install(*args)
    assert first.returncode == 0, first.stdout + first.stderr
    before = home_state(host)
    options = host.stack.options
    assert options and any(p.endswith("app.json") for p in before)
    host.stack.asked.clear()
    again = host.install(*args)
    assert again.returncode == 0, again.stdout + again.stderr
    assert [c for c in changes(again) if c.startswith("systemctl")] == []
    assert home_state(host) == before
    assert "image.build" not in host.stack.ops() and host.stack.options == options, host.stack.ops()


# --- INST-26, INST-53, INST-54, INST-55 ------------------------------------------------------------

def test_inst_26_a_skipped_driver_gets_nothing(host):
    """INST-26: --skip web (repeatable, with --skip orchestrator): no hook, launcher or unit of either; their containers: test_web_options.py."""
    ready(host)
    done = host.install("--skip", "web", "--skip", "orchestrator")
    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(p.name for p in host.bin().iterdir()) == ["claude-sandbox"]
    assert drivers_units(host.user_units()) == []
    assert [c for c in done.log if c.startswith("npm") or "claude-sandbox-web" in c or "orchestrator" in c] == []


def test_inst_53_skip_naming_no_driver_stops_naming_the_drivers_before_changing_anything(host):
    """INST-53."""
    ready(host)
    done = host.install("--skip", "zzz")
    assert done.returncode != 0 and "zzz" in done.stderr
    assert all(name in done.stderr for name in ("cli", "orchestrator", "web"))
    assert done.log == [] and not host.home.exists()


def test_inst_54_a_skipped_driver_keeps_what_an_earlier_run_installed(host):
    """INST-54: the launcher an earlier run linked, of another checkout even, is as it was. Its containers: test_web_options.py."""
    ready(host)
    assert host.install().returncode == 0
    launcher = host.bin() / "claude-sandbox"
    launcher.unlink()
    launcher.symlink_to("/elsewhere/run.sh")
    done = host.install("--skip", "cli")
    assert done.returncode == 0, done.stdout + done.stderr
    assert launcher.is_symlink() and os.readlink(launcher) == "/elsewhere/run.sh"


def test_inst_55_a_flag_of_a_skipped_driver_is_ignored_and_said(host):
    """INST-55: --bind with --skip web: said, ignored (a HOST that is no address of the host's stops nothing: STK-32), and the run goes on."""
    ready(host)
    done = host.install("--skip", "web", "--bind", "no-such-name.invalid")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "--bind" in done.stderr and "ignored" in done.stderr
    assert not host.stack.options.get("web"), host.stack.options


# --- INST-27 ---------------------------------------------------------------------------------------

def test_inst_27_dev_also_installs_the_test_tools(host):
    """INST-27: with --dev, the environment's dev group (pytest, Playwright) and Playwright's
    Chromium; without it, neither."""
    ready(host)
    plain = host.install("--skip", "web")
    assert plain.returncode == 0 and all("--no-dev" in c for c in calls(plain, "uv sync"))
    assert not [c for c in plain.log if "playwright install" in c]
    dev = host.install("--skip", "web", "--dev")
    assert dev.returncode == 0, dev.stdout + dev.stderr
    assert calls(dev, "uv sync") and all("--no-dev" not in c for c in calls(dev, "uv sync"))
    assert [c for c in dev.log if "playwright install chromium" in c]


# --- INST-28, INST-50, INST-51, INST-45 ------------------------------------------------------------

def test_inst_28_inst_50_a_project_is_configured_in_its_group_which_is_added_to_the_groups(host):
    """INST-28: DIR's origin as a project of group NAME, in <its name>.json; INST-50: NAME added to
    the system's groups, once, the others kept."""
    ready(host)
    (app := host.tmp / "app").mkdir()
    config = host.home / ".config/claude-sandbox"
    config.mkdir(parents=True)
    (config / "settings.json").write_text(json.dumps({"groups": ["home"], "agents": {}}))
    done = host.install("--skip", "web", "--group", "work", "--project", app)
    assert done.returncode == 0, done.stdout + done.stderr
    project = json.loads((config / "projects/app.json").read_text())
    # CFG-04: the repo is the project file's own `repo`, no plugin's setting
    assert project["group"] == "work" and project.get("repo") == "https://github.com/o/app.git", project
    assert json.loads((config / "settings.json").read_text()) == {"groups": ["home", "work"], "agents": {}}
    assert host.install("--skip", "web", "--group", "work").returncode == 0
    assert json.loads((config / "settings.json").read_text())["groups"] == ["home", "work"]


def test_inst_45_an_existing_project_file_is_left_unchanged(host):
    """INST-45."""
    ready(host)
    (app := host.tmp / "app").mkdir()
    projects = host.home / ".config/claude-sandbox/projects"
    projects.mkdir(parents=True)
    (projects / "app.json").write_text(mine := '{"group": "mine", "note": "edited"}')
    done = host.install("--skip", "web", "--group", "work", "--project", app)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (projects / "app.json").read_text() == mine


def test_inst_51_a_project_without_a_group_stops_before_changing_anything(host):
    """INST-51."""
    ready(host)
    (app := host.tmp / "app").mkdir()
    done = host.install("--project", app)
    assert done.returncode != 0 and "--group" in done.stderr
    assert done.log == [] and not host.home.exists()
