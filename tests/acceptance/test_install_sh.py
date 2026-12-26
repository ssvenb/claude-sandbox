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
WEB = "claude-sandbox-web.service"


def home_state(host):
    """What is in HOME: each path's content (a link's target) and mode."""
    found = {}
    for p in sorted(host.home.rglob("*")) if host.home.exists() else []:
        found[str(p)] = (os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None,
                         stat.S_IMODE(p.lstat().st_mode))
    return found


def ready(host):
    """A host with what install.sh needs: a systemd user session, Node for the web driver's hook,
    git (a checkout's origin) and jq for real."""
    host.session()
    host.node()
    host.stub("jq", 'exec /usr/bin/jq "$@"\n')
    host.stub("git", 'echo https://github.com/o/app.git\n')


def effective_exec_start(host, unit):
    """The command systemd runs for a user unit: its ExecStart=, as its drop-ins (in order) set it."""
    lines = (host.user_units() / unit).read_text().splitlines()
    dropins = host.user_units() / f"{unit}.d"
    for conf in sorted(dropins.glob("*.conf")) if dropins.is_dir() else []:
        lines += conf.read_text().splitlines()
    command = None
    for line in lines:
        if line.startswith("ExecStart="):
            command = line[len("ExecStart="):] or None
    return command


# --- INST-19, INST-20 ------------------------------------------------------------------------------

def test_inst_19_install_sh_installs_the_environment_and_every_driver(host):
    """INST-19: as NAME, without root: the Python environment, and every driver under drivers/
    (cli, orchestrator, web): their hooks, launchers and units."""
    ready(host)
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert [c for c in calls(done, "uv sync") if f"--project {REPO}" in c]
    assert sorted(p.name for p in host.bin().iterdir()) == ["claude-sandbox", "claude-sandbox-web"]
    assert [n for n in drivers_units(host.user_units()) if n.endswith(".service")] == [
        "claude-sandbox-orchestrator.service", WEB]  # beside the user's executor's (JOB-03)
    assert "npm run build" in done.log  # the web driver's hook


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
    same arguments and environment, nothing in HOME differs, no unit is enabled, reloaded or
    restarted, and the run exits 0."""
    ready(host)
    (app := host.tmp / "app").mkdir()
    args = ("--dev", "--group", "work", "--project", app, "--bind", "box.vpn.example")
    first = host.install(*args)
    assert first.returncode == 0, first.stdout + first.stderr
    before = home_state(host)
    assert any(p.endswith("bind.conf") for p in before) and any(p.endswith("app.json") for p in before)
    again = host.install(*args)
    assert again.returncode == 0, again.stdout + again.stderr
    assert [c for c in changes(again) if c.startswith("systemctl")] == []
    assert home_state(host) == before


# --- INST-26, INST-53, INST-54, INST-55 ------------------------------------------------------------

def test_inst_26_a_skipped_driver_gets_nothing(host):
    """INST-26: --skip web (repeatable, with --skip orchestrator): no hook, launcher or unit of either."""
    ready(host)
    done = host.install("--skip", "web", "--skip", "orchestrator")
    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(p.name for p in host.bin().iterdir()) == ["claude-sandbox"]
    assert drivers_units(host.user_units()) == []  # the user's executor's aside (JOB-03)
    assert [c for c in done.log if c.startswith("npm") or WEB in c or "orchestrator" in c] == []


def test_inst_53_skip_naming_no_driver_stops_naming_the_drivers_before_changing_anything(host):
    """INST-53."""
    ready(host)
    done = host.install("--skip", "zzz")
    assert done.returncode != 0 and "zzz" in done.stderr
    assert all(name in done.stderr for name in ("cli", "orchestrator", "web"))
    assert done.log == [] and not host.home.exists()


def test_inst_54_a_skipped_driver_keeps_what_an_earlier_run_installed(host):
    """INST-54: its launcher, unit and drop-in, as they were; its unit neither restarted nor
    repointed."""
    ready(host)
    assert host.install("--bind", "box").returncode == 0
    unit = host.user_units() / WEB
    unit.write_text(unit.read_text().replace(f"{REPO}/drivers/web/serve.sh", "/elsewhere/drivers/web/serve.sh"))
    before = home_state(host)
    done = host.install("--skip", "web")
    assert done.returncode == 0, done.stdout + done.stderr
    after = home_state(host)
    web = [p for p in before if "web" in p and "environment" not in p]
    assert web and {p: after.get(p) for p in web} == {p: before[p] for p in web}
    assert [c for c in done.log if WEB in c] == []


def test_inst_55_a_flag_of_a_skipped_driver_is_ignored_and_said(host):
    """INST-55: --bind with --skip web: said, ignored, and the run goes on."""
    ready(host)
    done = host.install("--skip", "web", "--bind", "box")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "--bind" in done.stderr and "ignored" in done.stderr
    assert not (host.user_units() / f"{WEB}.d").exists() and not (host.user_units() / WEB).exists()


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


# --- INST-29, INST-109; SECURITY.md: INST-30, INST-102 --------------------------------------------

def test_inst_29_inst_30_bind_has_the_web_service_listen_on_host_without_a_login(host):
    """INST-29, INST-30: the web unit (a user unit) runs its server with --bind HOST and
    --insecure-no-login."""
    ready(host)
    done = host.install("--bind", "box.vpn.example")
    assert done.returncode == 0, done.stdout + done.stderr
    command = effective_exec_start(host, WEB).split()
    assert command[0] == f"{REPO}/drivers/web/serve.sh"
    at = command.index("--bind")
    assert command[at + 1] == "box.vpn.example" and "--insecure-no-login" in command


def test_inst_109_inst_102_without_bind_the_web_service_is_on_loopback_with_its_login(host):
    """INST-109, INST-102: whatever an earlier run was given, a run without --bind has the web
    unit run its server without --bind (its default, loopback) and without --insecure-no-login,
    and restarts it onto that."""
    ready(host)
    assert host.install("--bind", "box.vpn.example").returncode == 0
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert effective_exec_start(host, WEB) == f"{REPO}/drivers/web/serve.sh"
    assert f"systemctl --user restart {WEB}" in done.log
    fresh = host.install()
    assert fresh.returncode == 0 and effective_exec_start(host, WEB) == f"{REPO}/drivers/web/serve.sh"
