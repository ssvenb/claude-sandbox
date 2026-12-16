"""plugins/data-mounts: the project's own data directory."""
import pytest
from support.harness import load

# --- data-mounts ---------------------------------------------------------------------------

@pytest.mark.parametrize("config, mode", [({}, "rw"), ({"readOnly": False}, "rw"), ({"readOnly": True}, "ro"),
                                          ({"readOnly": "true"}, "ro"), ({"readOnly": 1}, "rw"), ({"readOnly": 1.0}, "rw"),
                                          ({"readOnly": "True"}, "rw")])
def test_data_mounts_the_projects_own_directory(sb, config, mode):
    sb.config({"plugins": {"data-mounts": config}})  # the file is project.json → project "project"
    data = sb.home / ".local/share/claude-sandbox/data/project"
    assert sb.plugin("data-mounts").ok().mounts == [f"{data}:/data" + (":ro" if mode == "ro" else "")]
    assert data.is_dir()


def test_data_mounts_names_the_directory_after_the_repo_without_a_project_file(sb):
    data = sb.tmp / "xdg/claude-sandbox/data/my-repo"
    run = sb.plugin("data-mounts", REPO_URL="https://github.com/me/my-repo.git",
                    XDG_DATA_HOME=sb.tmp / "xdg")
    assert run.ok().mounts == [f"{data}:/data"]


@pytest.mark.parametrize("url", ["..", "/x/.git", ".git", ".", "/", "//", "/x/..", "../"])
def test_data_mounts_refuses_a_name_that_is_no_directory_of_its_own(sb, url):
    """SEC-18, DM-04: the project's own directory and nothing else, never data/ itself or its parent."""
    sb.plugin("data-mounts", REPO_URL=url).dies("cannot name a data directory after")
    assert not (sb.home / ".local/share/claude-sandbox/data").exists()


@pytest.mark.parametrize("path, name", [("a/b/c.json", "c.json"), ("a/b/", "b"), ("b", "b"), ("/", "/"), ("", ""),
                                        ("git@github.com:me/repo.git", "repo.git")])
def test_data_mounts_names_it_as_basename_does(path, name):
    assert load("plugins/data-mounts/plugin.py").basename(path) == name


@pytest.mark.parametrize("config", [{}, {"readOnly": False}, {"readOnly": True}])
def test_data_mounts_hands_a_sibling_data_read_only_whatever_read_only_says(sb, config):
    """DEV-103: the demo container gets /data read-only, whatever readOnly gives the sandbox."""
    sb.config({"plugins": {"data-mounts": config}})
    data = sb.home / ".local/share/claude-sandbox/data/project"
    run = sb.plugin("data-mounts", during=lambda stage: print(*stage.spec.spec_of("data-mounts"), sep="\n")).ok()
    assert run.out.splitlines()[-1] == f"mount:ro:/data:{data}"
