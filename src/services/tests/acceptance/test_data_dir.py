"""Acceptance tests of REQUIREMENTS.md's SBX-09 (the sandbox service's `run.pass_data_dir`), DM-01 and
DM-02 end to end, and SECURITY.md's DM-04 and SEC-18: the project's data directory, named, made and
mounted by the sandbox service, never by the hook that asks for it.

A run end to end (conftest.py's `cred`: a checkout of the test's own, its plugins run in the sandbox
service's job for the run), with a stand-in plugin `probe` whose start hook calls
`run.pass_data_dir(container_dir, read_only)` and logs what it got (the value, or the error's kind and
text), and, where named, the shipped data-mounts plugin. What the run's container gets is read off the
container the run created (the fake Docker's `create`: its binds, "source:target[:ro]")."""
import os
import stat
from pathlib import Path

import pytest
from support.harness import FakeDocker

from acceptance.services import agents_container


pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

# SVC-18: the kinds of a service's errors; a hook's call the service refused or failed raises one.
KINDS = {"bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}
DATA = ".local/share/claude-sandbox/data"  # under HOME, whatever XDG_DATA_HOME says

PROBE = '''
import json, os

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps(what) + "\\n")

def tried(fn):
    try:
        return {"ok": fn()}
    except Exception as e:
        return {"kind": getattr(e, "kind", None), "text": f"{type(e).__name__}: {e}"}

def register(api):
    api.on_start(start)

def start(run):
    target = run.env.get("PROBE_DIR") or "/probe-data"
    read_only = run.env.get("PROBE_RO") == "1"
    log(what="data", **tried(lambda: run.pass_data_dir(target, read_only)))
'''


def entries(done, what):
    return [e for e in done.log if e.get("what") == what]


def created(cred) -> list[dict]:
    """Every container the run created, as Docker's create got it."""
    return FakeDocker(cred.sb.tmp / "fake-docker").created()


def binds_at(container: dict, target: str) -> list[list[str]]:
    """The container's binds at `target`, each split: [source, target, *mode]."""
    return [b.split(":") for b in (container.get("HostConfig") or {}).get("Binds") or [] if b.split(":")[1:2] == [target]]


def the_runs_container(cred, done) -> dict:
    found = [c for c in created(cred) if c["name"] == agents_container(cred.sb.env["RUN_ID"])]
    assert found, f"the run created no container:\n{done.said}"
    return found[0]


def said(done) -> dict:
    [got] = entries(done, "data") or [None]
    assert got is not None, f"the probe's hook never ran:\n{done.said}"
    return got


def project_file(cred, name: str) -> Path:
    """The run's project file, under the file name `name`: a hard link of the one cred() writes
    (sb.tmp/project.json, rewritten in place on each run), so the run's project is named after `name`."""
    sb = cred.sb
    original = sb.tmp / "project.json"
    original.touch()
    link = sb.tmp / "named" / name
    link.parent.mkdir(exist_ok=True)
    os.link(original, link)
    return link


def is_rw(bind: list[str]) -> bool:
    return bind[2:] in ([], ["rw"])


# --- SBX-09: made where missing, mounted where asked --------------------------------------------------

@pytest.mark.parametrize("read_only", [False, True], ids=["read-write", "read-only"])
def test_SBX_09_pass_data_dir_makes_the_projects_data_directory_mode_0700_and_mounts_it(cred, read_only):
    """SBX-09: run.pass_data_dir(container_dir, read_only): the sandbox service makes
    ~/.local/share/claude-sandbox/data/<project> (the project file project.json: `project`), missing
    with its parents, mode 0700, owned by the user, and mounts it at container_dir in the run's
    container, read-only where read_only is true."""
    cred.plugin("probe", PROBE, priority=10)
    data = cred.sb.home / DATA / "project"
    assert not (cred.sb.home / ".local/share/claude-sandbox").exists()
    done = cred("probe", PROBE_RO="1" if read_only else "0")
    got = said(done)
    assert "ok" in got, f"SBX-09: run.pass_data_dir failed: {got}"
    assert data.is_dir() and not data.is_symlink(), f"SBX-09: {data} was not made:\n{done.said}"
    st = data.stat()
    assert stat.S_IMODE(st.st_mode) == 0o700, f"SBX-09: {data} has mode {oct(stat.S_IMODE(st.st_mode))}, not 0700"
    assert st.st_uid == os.getuid(), "SBX-09: the data directory is not owned by the user"
    mounts = binds_at(the_runs_container(cred, done), "/probe-data")
    assert [m[0] for m in mounts] == [str(data)], f"SBX-09: not mounted at /probe-data: {mounts}"
    assert (mounts[0][2:] == ["ro"]) if read_only else is_rw(mounts[0]), f"SBX-09: read_only={read_only}: {mounts}"


def test_SBX_09_SEC_18_the_data_directory_is_under_HOME_whatever_XDG_DATA_HOME_says(cred):
    """SBX-09, SEC-18: XDG_DATA_HOME set, and a project's data directory there: the run's container gets ~/.local/share/claude-sandbox/data/<project>, made as
    ever, and nothing of what XDG_DATA_HOME names, where nothing is made."""
    cred.plugin("probe", PROBE, priority=10)
    xdg = cred.sb.tmp / "xdg"
    (xdg / "claude-sandbox/data/project").mkdir(parents=True)
    before = sorted(xdg.rglob("*"))
    done = cred("probe", "data-mounts", XDG_DATA_HOME=str(xdg))
    assert "kind" not in said(done), said(done)
    data = cred.sb.home / DATA / "project"
    assert data.is_dir() and stat.S_IMODE(data.stat().st_mode) == 0o700, f"SBX-09: {data} was not made:\n{done.said}"
    container = the_runs_container(cred, done)
    assert [m[0] for m in binds_at(container, "/probe-data") + binds_at(container, "/data")] == [str(data)] * 2
    assert not [b for b in container["HostConfig"]["Binds"] if b.startswith(str(xdg))], "SEC-18: a directory under XDG_DATA_HOME is mounted"
    assert sorted(xdg.rglob("*")) == before, "SBX-09: made under XDG_DATA_HOME"


def test_SBX_09_an_existing_data_directory_keeps_its_mode_and_content(cred):
    """SBX-09: the project's data directory there already (mode 0750, a file in it): its mode, owner
    and content are left as they are, and it is the one mounted."""
    cred.plugin("probe", PROBE, priority=10)
    data = cred.sb.home / DATA / "project"
    data.mkdir(parents=True)
    data.chmod(0o750)
    (data / "kept").write_text("from the last session")
    (data / "kept").chmod(0o640)
    before = sorted(p.name for p in data.iterdir())
    done = cred("probe")
    assert "kind" not in said(done), said(done)
    assert stat.S_IMODE(data.stat().st_mode) == 0o750, "SBX-09: an existing data directory's mode was changed"
    assert data.stat().st_uid == os.getuid()
    assert sorted(p.name for p in data.iterdir()) == before, "SBX-09: an existing data directory's content was changed"
    assert (data / "kept").read_text() == "from the last session"
    assert stat.S_IMODE((data / "kept").stat().st_mode) == 0o640
    assert [m[0] for m in binds_at(the_runs_container(cred, done), "/probe-data")] == [str(data)]


@pytest.mark.parametrize("file, project", [("my-app.json", "my-app"), ("svc.v2.json", "svc.v2"), ("plain", "plain")])
def test_SBX_09_the_service_names_the_directory_after_the_project_file(cred, file, project):
    """SBX-09: the sandbox service works the project's name out itself: the project file's name without
    .json (the hook passes no name and no path)."""
    cred.plugin("probe", PROBE, priority=10)
    named = project_file(cred, file)
    done = cred("probe", PROBE_DIR="/named", PROJECT_CONFIG_FILE=str(named))
    assert "kind" not in said(done), said(done)
    data = cred.sb.home / DATA / project
    assert data.is_dir(), f"SBX-09: {data} not made; there: {sorted(os.listdir(cred.sb.home / DATA)) if (cred.sb.home / DATA).is_dir() else None}"
    assert [m[0] for m in binds_at(the_runs_container(cred, done), "/named")] == [str(data)]


@pytest.mark.parametrize("link", ["leaf", "data", "claude-sandbox"])
def test_SBX_09_a_symlink_in_the_path_makes_and_mounts_nothing_and_the_hook_gets_an_error(cred, link):
    """SBX-09: a component of the data directory's path is a symbolic link (the project's directory,
    data/, claude-sandbox/): the sandbox service makes nothing (neither there nor where the link points)
    and mounts nothing; the hook's call fails with the service's error (a kind of SVC-18's)."""
    cred.plugin("probe", PROBE, priority=10)
    share = cred.sb.home / ".local/share"
    elsewhere = cred.sb.tmp / "elsewhere"
    elsewhere.mkdir()
    at = {"leaf": share / "claude-sandbox/data/project", "data": share / "claude-sandbox/data",
          "claude-sandbox": share / "claude-sandbox"}[link]
    at.parent.mkdir(parents=True, exist_ok=True)
    at.symlink_to(elsewhere)
    done = cred("probe")
    got = said(done)
    assert got.get("kind") in KINDS, f"SBX-09: run.pass_data_dir through a symbolic link ({at}) did not fail: {got}"
    assert list(elsewhere.iterdir()) == [], f"SBX-09: made through the symbolic link: {list(elsewhere.rglob('*'))}"
    for c in created(cred):
        assert binds_at(c, "/probe-data") == [], f"SBX-09: mounted through a symbolic link: {binds_at(c, '/probe-data')}"


# --- DM-01, DM-02 end to end: data-mounts has the sandbox service mount it ------------------------------

@pytest.mark.parametrize("settings, read_only", [({}, False), ({"readOnly": False}, False), ({"readOnly": True}, True)])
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


def test_DM_04_the_same_run_with_a_good_name_starts(cred):
    """DM-04's control: the same run, its project file a good name (good.json): it starts."""
    cred.plugin("probe", PROBE, priority=10)
    named = project_file(cred, "good.json")
    done = cred("probe", "data-mounts", PROJECT_CONFIG_FILE=str(named))
    assert "kind" not in said(done), said(done)
    assert done.returncode == 0 and done.created, done.said
