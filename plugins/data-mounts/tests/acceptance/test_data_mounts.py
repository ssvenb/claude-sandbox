"""Acceptance tests of REQUIREMENTS.md's Plugins › data-mounts (DM-01, DM-02): what its host stage
mounts at /data, on the project's configuration and the host's environment."""
import pytest


def test_DM_01_the_projects_directory_is_made_and_mounted_at_data(sb):
    """DM-01: the project file project.json, no XDG_DATA_HOME: ~/.local/share/claude-sandbox/data/project,
    made since it is missing, mounted at /data."""
    sb.config({"plugins": {"data-mounts": {}}})
    data = sb.home / ".local/share/claude-sandbox/data/project"
    assert not data.exists()
    assert sb.plugin("data-mounts").ok().mounts == [f"{data}:/data"]
    assert data.is_dir()


def test_DM_01_under_xdg_data_home_where_set(sb):
    """DM-01: XDG_DATA_HOME set: the directory is under it."""
    sb.config({"plugins": {"data-mounts": {}}})
    xdg = sb.tmp / "xdg"
    data = xdg / "claude-sandbox/data/project"
    assert sb.plugin("data-mounts", XDG_DATA_HOME=xdg).ok().mounts == [f"{data}:/data"]
    assert data.is_dir()


def test_DM_01_files_survive_from_one_session_to_the_next(sb):
    """DM-01: the same directory every session, what it holds kept."""
    sb.config({"plugins": {"data-mounts": {}}})
    first = sb.plugin("data-mounts").ok().mounts
    data = sb.home / ".local/share/claude-sandbox/data/project"
    (data / "kept").write_text("x")
    assert sb.plugin("data-mounts").ok().mounts == first
    assert (data / "kept").read_text() == "x"


@pytest.mark.parametrize("repo, name", [("https://github.com/me/my-repo.git", "my-repo"),
                                        ("git@github.com:me/other", "other")])
def test_DM_01_without_a_project_file_the_repos_name(sb, repo, name):
    """DM-01: no project file: the repo's name without .git."""
    data = sb.home / f".local/share/claude-sandbox/data/{name}"
    assert sb.plugin("data-mounts", REPO_URL=repo).ok().mounts == [f"{data}:/data"]


def test_DM_01_with_neither_repo(sb):
    """DM-01: neither a project file nor a repo: `repo`."""
    data = sb.home / ".local/share/claude-sandbox/data/repo"
    assert sb.plugin("data-mounts").ok().mounts == [f"{data}:/data"]


@pytest.mark.parametrize("settings, read_only", [({}, False), ({"readOnly": False}, False), ({"readOnly": True}, True)])
def test_DM_02_read_only_where_read_only_is_true(sb, settings, read_only):
    """DM-02: readOnly true: /data mounted read-only; false or unset (the default): read-write."""
    sb.config({"plugins": {"data-mounts": settings}})
    data = sb.home / ".local/share/claude-sandbox/data/project"
    assert sb.plugin("data-mounts").ok().mounts == [f"{data}:/data" + (":ro" if read_only else "")]
