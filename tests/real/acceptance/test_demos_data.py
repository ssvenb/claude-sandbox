"""The project's data in a run's demo container (REQUIREMENTS.md: DEV-103, SBX-09; SECURITY.md: SEC-18), with data-mounts, whose the data directory is, beside dev-server: the rest is dev-server's own test_dev_server.py."""
import pytest
from support.harness import load

its = load("plugins/dev-server/tests/acceptance/test_dev_server.py")
docker, items, until, COMMAND = its.conftest.docker, its.items, its.until, its.COMMAND  # the first a fixture, by name


@pytest.mark.parametrize("data_settings", [{}, {"readOnly": False}, {"readOnly": True}],
                         ids=["readOnly unset", "readOnly false", "readOnly true"])
def test_DEV_103_the_demo_gets_the_projects_data_read_only_whatever_read_only_says(sb, hosted, docker, data_settings):
    """DEV-103, SBX-09, SEC-18: a run with a demo (DEV-74) and data-mounts enabled: the demo container
    gets the project's data directory at /data read-only, whether data-mounts' readOnly is
    unset, false or true, and nothing else at /data. (What the run's own container gets, and the mode
    it has, is src/services/sandbox/tests/acceptance/test_data_dir.py's: the sandbox service mounts it.)"""
    sb.config({"plugins": {"dev-server": {"command": COMMAND, "port": 5173}, "data-mounts": data_settings}})
    stage = hosted("data-mounts dev-server", SANDBOX_DEMO="1")
    until(lambda: items(sb), "the demo's link")
    stage.finish()
    data = sb.home / ".local/share/claude-sandbox/data/project"
    [created] = docker.created()
    binds = created["HostConfig"].get("Binds") or []
    at_data = [b for b in binds if b.split(":")[1:2] == ["/data"]]
    assert at_data == [f"{data}:/data:ro"], binds
