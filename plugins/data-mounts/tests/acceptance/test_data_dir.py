"""The project's data directory as data-mounts has the sandbox service make and mount it, in a run end to end (REQUIREMENTS.md › Plugins › data-mounts: DM-01, DM-02; SECURITY.md: DM-04,
SEC-18, SEC-19)."""
import os
import shutil
import stat

import pytest
from support.harness import REPO

from acceptance.data_dir import DATA, PROBE, binds_at, created, is_rw, project_file, said, the_runs_container

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")


@pytest.fixture
def cred(cred):
    """A run of a checkout of the test's own (services_fixtures.py), with this plugin in it."""
    shutil.copytree(REPO / "plugins/data-mounts", cred.copy.plugins / "data-mounts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    return cred


# --- DM-01, DM-02 end to end: data-mounts has the sandbox service mount it ------------------------------

@pytest.mark.parametrize("settings, read_only", [({}, False), ({"readOnly": True}, True)])
def test_DM_01_DM_02_data_mounts_has_the_projects_data_directory_made_and_mounted_at_data(cred, settings, read_only):
    """DM-01, DM-02, SBX-09: data-mounts enabled: the run's container gets the project's data directory
    at /data (read-only where readOnly is true), made by the sandbox service (mode 0700, SBX-09; not
    the plugin's own makedirs)."""
    data = cred.sb.home / DATA / "project"
    done = cred("data-mounts", config={"plugins": {"data-mounts": {"enabled": True, **settings}}})
    assert done.returncode == 0, f"exit {done.returncode}\n{done.said}"
    assert data.is_dir()
    assert stat.S_IMODE(data.stat().st_mode) == 0o700, \
        f"DM-01, SBX-09: {data} has mode {oct(stat.S_IMODE(data.stat().st_mode))}: not made by the sandbox service"
    mounts = binds_at(the_runs_container(cred, done), "/data")
    assert [m[0] for m in mounts] == [str(data)], mounts
    assert (mounts[0][2:] == ["ro"]) if read_only else is_rw(mounts[0]), mounts


def test_DM_01_files_survive_from_one_session_to_the_next(cred):
    """DM-01: the same directory every run, what it holds kept."""
    first = cred("data-mounts")
    assert first.returncode == 0, first.said
    data = cred.sb.home / DATA / "project"
    (data / "kept").write_text("x")
    second = cred("data-mounts")
    assert second.returncode == 0, second.said
    assert (data / "kept").read_text() == "x"
    assert [m[0] for m in binds_at(created(cred)[-1], "/data")] == [str(data)]


# --- SEC-18: the project's own directory and nothing else ----------------------------------------------

def test_SEC_18_the_runs_container_gets_the_projects_own_data_directory_and_nothing_else_of_data(cred):
    """SEC-18: other projects' directories there: the run's container gets the project's own
    directory, never data/ itself, nor another project's, nor anything else under data/."""
    root = cred.sb.home / DATA
    for other in ("other", "project-old"):
        (root / other).mkdir(parents=True)
        (root / other / "secret").write_text(other)
    done = cred("data-mounts")
    assert done.returncode == 0, done.said
    container = the_runs_container(cred, done)
    under = [b for b in (container.get("HostConfig") or {}).get("Binds") or []
             if os.path.realpath(b.split(":")[0]).startswith(os.path.realpath(root))]
    assert [b.split(":")[:2] for b in under] == [[str(root / "project"), "/data"]], \
        f"SEC-18: the run's container gets more of data/ than the project's own directory: {under}"


def test_SEC_19_without_data_mounts_nothing_of_data_is_mounted(cred):
    """SEC-19: data-mounts not switched on, the project's data directory there from an earlier run: nothing under
    ~/.local/share/claude-sandbox/data is in the run's container."""
    (cred.sb.home / DATA / "project").mkdir(parents=True)
    done = cred.ok(cred())
    binds = (the_runs_container(cred, done).get("HostConfig") or {}).get("Binds") or []
    assert not [b for b in binds if b.startswith(str(cred.sb.home / DATA))], f"SEC-19: {binds}"


# --- DM-04: a project's name that is no directory of its own -------------------------------------------

@pytest.mark.parametrize("file, name", [(".json", ""), ("..json", "."), ("...json", "..")])
def test_DM_04_a_bad_project_name_is_refused_by_the_sandbox_service_before_the_container_starts(cred, file, name):
    """DM-04 (SECURITY.md), SBX-09: the project's name empty, `.` or `..` (its file .json, ..json,
    ...json): the sandbox service refuses the pass_data_dir call (the kind `refused`), makes and mounts
    nothing, and the run (data-mounts enabled) stops with an error message before its container starts.
    (A name holding a `/` or a NUL cannot come from a file's name or a variable of the environment.)"""
    cred.plugin("probe", PROBE, priority=10)
    named = project_file(cred, file)
    done = cred("probe", "data-mounts", PROJECT_CONFIG_FILE=str(named))
    got = said(done)
    assert got.get("kind") == "refused", f"DM-04: the project name {name!r}: pass_data_dir answered {got}"
    assert done.returncode != 0, f"DM-04: the run with the project name {name!r} did not stop:\n{done.said}"
    assert not done.created, f"DM-04: the container was created for the project name {name!r}"
    assert done.said.strip(), "DM-04: the run stopped without an error message"
    share = cred.sb.home / ".local/share"
    assert not (share / "claude-sandbox").exists() or list((share / "claude-sandbox").rglob("*")) == [], \
        f"DM-04: made for the project name {name!r}: {list((share / 'claude-sandbox').rglob('*'))}"
