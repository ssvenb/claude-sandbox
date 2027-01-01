"""Docker's build cache (REQUIREMENTS.md › Installation and running › Docker's build cache): what
install-host.sh does to /etc/docker/daemon.json (DOCKER_DAEMON_JSON here), and what install.sh
only checks."""
import json
import os

import pytest

from acceptance.installers import ME, calls, changes, drivers, file_hosts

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


# --- INST-149, INST-150 ----------------------------------------------------------------------------

def systemd(host, state: str, starts: bool = True):
    """Root's systemctl on a host whose docker.service is in `state` (its ActiveState), and comes up when it is started or restarted, or, without `starts`, does not, as where another run's restart has just had it."""
    file = host.tmp / "docker-state"
    file.write_text(state)
    after = f'echo active >"{file}"; exit 0' if starts else f'echo failed >"{file}"; echo "Job for docker.service failed." >&2; exit 1'
    host.stub("systemctl", f'case "$*" in\n'
                           f'  "restart docker"*|"start docker"*) {after} ;;\n'
                           f'  *--user*) exit 1 ;;\n'
                           f'  is-active*docker*) [ "$(cat "{file}")" = active ] && echo active || {{ cat "{file}"; exit 3; }} ;;\n'
                           f'  is-failed*docker*) cat "{file}"; [ "$(cat "{file}")" = failed ] ;;\n'
                           f'  show*docker*) case "$*" in *--value*) cat "{file}" ;; *) echo "ActiveState=$(cat "{file}")" ;; esac ;;\n'
                           f'  is-active*) [ -e "{host.tmp}/active-$3" ] ;;\n'
                           f'  enable*) touch "{host.tmp}/active-$3" ;;\n'
                           'esac\n')
    return lambda: file.read_text().strip()


STARTS = ("systemctl restart docker", "systemctl start docker", "service docker")


def test_INST_149_a_docker_that_does_not_start_again_is_said_to_be_down_and_the_run_goes_on(host):
    """INST-149, INST-49: the build cache is set, and Docker does not come up at the restart: install-host.sh warns, on standard error, that Docker is down, and does not say that the cache is not set, which it is; it goes on to what follows (the broker's units,
    root's unit) and ends with exit status 0."""
    host.root()
    host.cache("2GB")
    now = systemd(host, "active", starts=False)
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.keep() == "40GB" and now() == "failed", f"the check itself: {host.keep()}, {now()}"
    warned = [line for line in done.stderr.splitlines() if "down" in line.lower() and "docker" in line.lower()]
    assert warned, f"INST-149: not said that Docker is down:\n{done.stderr[-2000:]}"
    said = done.stdout + done.stderr
    assert "unchanged" not in said and "cache" in said, f"INST-149: not said that the cache is set, or that it is not:\n{said[-2000:]}"
    assert (host.units / "claude-sandbox-broker.socket").exists(), "INST-149: it did not go on"


@pytest.mark.parametrize("gc", [GC, {"enabled": False}], ids=["40GB", "gc off"])
@pytest.mark.parametrize("starts", [True, False], ids=["it starts", "it does not"])
def test_INST_150_a_run_that_finds_a_docker_that_has_failed_starts_it(host, gc, starts):
    """INST-150, INST-18: the build cache is set already, or the collector off, and systemd says that Docker's unit has failed, as a run before may have left it: install-host.sh starts it once, leaves the file as it is and ends with exit status 0, saying that Docker is
    down where it did not come up; run once more with Docker up, it starts nothing."""
    host.root()
    host.daemon.write_text(text := json.dumps({"builder": {"gc": gc}}))
    now = systemd(host, "failed", starts)
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(calls(done, *STARTS)) == 1, f"INST-150: {done.log}"
    assert now() == ("active" if starts else "failed") and host.daemon.read_text() == text and not bak(host).exists()
    assert starts or [line for line in done.stderr.splitlines() if "down" in line.lower()], f"INST-149: {done.stderr[-1500:]}"
    if starts:
        again = host.install_host()
        assert again.returncode == 0 and calls(again, *STARTS) == [], f"INST-18: {again.log}"


@pytest.mark.parametrize("keep", ["40GB", "2GB"], ids=["the cache is set", "the cache is too small"])
def test_INST_146_INST_150_with_a_docker_that_somebody_stopped_it_stops_and_says_how_to_start_it(host, keep):
    """INST-146, INST-150: Docker does not answer and its unit is `inactive`, which is how systemd has one that somebody stopped: exit status 1, a message that Docker does not run, with `sudo systemctl start docker`, before the address range is looked at (the one given is none: INST-145); Docker is not started, and nothing is changed: no file, no unit, no build cache."""
    host.root()
    host.cache(keep)
    now = systemd(host, "inactive")
    host.stub("docker", '[ "$1 $2" != "compose version" ] || { echo 5.8.1; exit 0; }\necho "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?" >&2\nexit 1\n')
    before = file_hosts(host)
    done = host.install_host("--network-range", "10.213.0.0/28")
    assert done.returncode == 1 and "sudo systemctl start docker" in done.stderr.rpartition("❌")[2], f"INST-146: exit status {done.returncode}: {done.stderr[-1500:]}"
    assert "--network-range" not in done.stderr and "10.213.0.0/28" not in done.stderr, f"INST-146: the address range was looked at: {done.stderr[-1500:]}"
    assert now() == "inactive" and changes(done) == [] and file_hosts(host) == before, f"INST-146: it changed something: {changes(done)}"


def test_INST_150_a_docker_that_runs_is_not_started_anew(host):
    """INST-150, INST-18: the cache is set and Docker's unit is `active`: it is neither started nor restarted, status 0."""
    host.root()
    now = systemd(host, "active")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, *STARTS) == [] and now() == "active", f"INST-150: {done.log}"


def test_INST_149_INST_150_the_next_run_starts_the_docker_that_the_run_before_left_down(host):
    """INST-149, INST-150: the two together: a run whose restart fails, then one that finds the cache set and Docker failed: Docker is up after it."""
    host.root()
    host.cache("2GB")
    systemd(host, "active", starts=False)
    assert host.install_host().returncode == 0
    now = systemd(host, "failed")
    assert host.install_host().returncode == 0 and now() == "active", f"INST-150: Docker is {now()}"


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
