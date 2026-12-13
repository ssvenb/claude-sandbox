"""Docker's build cache (REQUIREMENTS.md › Installation and running › Docker's build cache): what
install-host.sh does to /etc/docker/daemon.json (DOCKER_DAEMON_JSON here), and what install.sh
only checks."""
import json
import os

import pytest

from acceptance.installers import ME, calls, changes, drivers

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")

GC = {"enabled": True, "defaultKeepStorage": "40GB"}


def bak(host):
    return host.daemon.with_name("daemon.json.bak")


# --- INST-39 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("before", [None, "", " \n\t\n", "{}", '{"builder": {"gc": {"defaultKeepStorage": "2GB"}}}',
                                    '{"builder": {"gc": {"enabled": true, "defaultKeepStorage": "39GB"}}}',
                                    '{"builder": {"gc": {"enabled": true, "defaultKeepStorage": 1073741824}}}',
                                    '{"builder": {"gc": {"enabled": true}}}'],
                         ids=["no file", "an empty file", "whitespace only", "no setting", "2GB", "39GB", "1 GiB in bytes", "no size"])
def test_inst_39_a_build_cache_under_40gb_is_set_to_keep_40gb(host, before):
    """INST-39: no file, an empty or whitespace-only one (no settings), or one keeping less than 40 GB
    (Docker's default where it says nothing): BuildKit's garbage collector set to keep 40 GB."""
    host.root()
    if before is None:
        host.daemon.unlink()
    else:
        host.daemon.write_text(before)
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(host.daemon.read_text())["builder"]["gc"] == GC


# --- INST-40, INST-48, INST-49 ---------------------------------------------------------------------

def test_inst_40_inst_48_inst_49_the_change_keeps_the_rest_saves_the_old_file_and_restarts_docker(host):
    """INST-40: whatever else the file says, kept; INST-48: the old file as daemon.json.bak, an older
    .bak replaced; INST-49: Docker restarted."""
    host.root()
    old = {"log-driver": "local", "builder": {"gc": {"defaultKeepStorage": "2GB", "policy": [{"keepStorage": "1GB"}]},
                                               "other": 1}, "features": {"buildkit": True}}
    host.daemon.write_text(text := json.dumps(old))
    bak(host).write_text("an older backup\n")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert bak(host).read_text() == text
    new = json.loads(host.daemon.read_text())
    assert new["builder"]["gc"]["defaultKeepStorage"] == "40GB" and new["builder"]["gc"]["enabled"] is True
    assert new["log-driver"] == "local" and new["features"] == {"buildkit": True} and new["builder"]["other"] == 1
    assert new["builder"]["gc"]["policy"] == [{"keepStorage": "1GB"}]
    assert "systemctl restart docker" in done.log


# --- INST-104 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '"40GB"', "null", "{} {}", "\n  x\n"])
def test_inst_104_a_daemon_json_that_is_no_json_object_stops_install_host_naming_it_unchanged(host, content):
    """INST-104: a file holding more than whitespace that is no JSON object: an error naming the
    file; the file as it was, no .bak, no restart."""
    host.root()
    host.daemon.write_text(content)
    done = host.install_host()
    assert done.returncode != 0 and str(host.daemon) in done.stderr
    assert host.daemon.read_text() == content and not bak(host).exists()
    assert calls(done, "systemctl restart", "service") == []


# --- INST-41 ---------------------------------------------------------------------------------------

def test_inst_41_containers_running_leave_daemon_json_unchanged_and_said(host):
    """INST-41."""
    host.root()
    host.cache("2GB")
    text = host.daemon.read_text()
    host.docker(running="abc123")
    done = host.install_host()
    assert host.daemon.read_text() == text and not bak(host).exists()
    assert "containers are running" in done.stderr and str(host.daemon) in done.stderr + done.stdout
    assert calls(done, "systemctl restart", "service") == []


# --- INST-42 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("gc", [{"enabled": True, "defaultKeepStorage": "40GB"},
                                {"enabled": True, "defaultKeepStorage": "1TB"},
                                {"enabled": True, "defaultKeepStorage": "50000MB"},
                                {"defaultKeepStorage": "100gb"},
                                {"enabled": True, "defaultMaxUsedSpace": "64GB"},
                                {"enabled": False},
                                {"enabled": False, "defaultKeepStorage": "1GB"}],
                         ids=["40GB", "1TB", "50000MB", "100gb", "64GB as defaultMaxUsedSpace", "gc off", "gc off with 1GB"])
def test_inst_42_a_build_cache_of_40gb_or_more_or_gc_off_is_left_unchanged(host, gc):
    """INST-42: the file as it was, no .bak, no restart."""
    host.root()
    host.daemon.write_text(text := json.dumps({"builder": {"gc": gc}, "debug": True}))
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.daemon.read_text() == text and not bak(host).exists()
    assert calls(done, "systemctl restart docker", "service docker") == []


# --- INST-43 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("before", ['{"builder": {"gc": {"defaultKeepStorage": "2GB"}}}', None], ids=["2GB", "no file"])
def test_inst_43_install_sh_only_checks_the_build_cache_and_names_the_command_that_sets_it(host, before):
    """INST-43: daemon.json left as it is, nothing run as root, and `sudo <checkout>/install-host.sh
    --user NAME` named."""
    host.session()
    if before is None:
        host.daemon.unlink()
    else:
        host.daemon.write_text(before)
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (host.daemon.read_text() if host.daemon.exists() else None) == before and not bak(host).exists()
    assert "build cache" in done.stderr and f"sudo {root}/install-host.sh --user {ME}" in done.stderr
    assert [c for c in changes(done) if not c.startswith("systemctl --user")] == []


def test_inst_43_install_sh_says_nothing_of_a_build_cache_that_is_set(host):
    """INST-43: set (40GB): nothing to name."""
    host.session()
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "build cache" not in done.stderr
