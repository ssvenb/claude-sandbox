"""Acceptance tests of REQUIREMENTS.md's SBX-09 (the sandbox service's `run.pass_data_dir`): the project's data directory, named, made and
mounted by the sandbox service, never by the hook that asks for it.

A run end to end (conftest.py's `cred`: a checkout of the test's own, its plugins run in the sandbox
service's job for the run), with a stand-in plugin `probe` whose start hook calls
`run.pass_data_dir(container_dir, read_only)` and logs what it got (the value, or the error's kind and
text), and, where named, `keeps`, which has it mounted. What the run's container gets is read off the
container the run created (the fake Docker's `create`: its binds, "source:target[:ro]")."""
import os
import stat

import pytest
from acceptance.data_dir import DATA, KINDS, PROBE, binds_at, created, is_rw, project_file, said, the_runs_container



pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
KEEPS = """
def register(api):
    api.on_start(lambda run: run.pass_data_dir("/data"))
"""  # a plugin that has the directory mounted, as one shipped does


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
    cred.plugin("keeps", KEEPS)
    xdg = cred.sb.tmp / "xdg"
    (xdg / "claude-sandbox/data/project").mkdir(parents=True)
    before = sorted(xdg.rglob("*"))
    done = cred("probe", "keeps", XDG_DATA_HOME=str(xdg))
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
