"""plugins/data-mounts: the project's own data directory."""
import pytest

# --- data-mounts ---------------------------------------------------------------------------

@pytest.mark.parametrize("config, mode", [({}, "rw"), ({"readOnly": False}, "rw"), ({"readOnly": True}, "ro")])
def test_data_mounts_the_projects_own_directory(sb, config, mode):
    sb.config({"plugins": {"data-mounts": config}})  # the file is project.json → project "project"
    data = sb.home / ".local/share/claude-sandbox/data/project"
    assert sb.plugin("data-mounts").ok().mounts == [f"{data}:/data" + (":ro" if mode == "ro" else "")]
    assert data.is_dir()


def test_data_mounts_names_the_directory_after_the_repo_without_a_project_file(sb):
    data = sb.tmp / "xdg/claude-sandbox/data/my-repo"
    run = sb.plugin("data-mounts", HOST_CWD="", REPO_URL="https://github.com/me/my-repo.git",
                    XDG_DATA_HOME=sb.tmp / "xdg")
    assert run.ok().mounts == [f"{data}:/data"]
