"""install-host.sh, through its command line (REQUIREMENTS.md › Installation and running ›
install-host.sh; SECURITY.md › Installation and running › install-host.sh): run over a host of
stand-ins (conftest.py), as root where `id -u` says 0."""
import json
import os
import re
import secrets
import shutil
import subprocess

import pytest
from support.harness import REPO

from acceptance import real_docker
from acceptance.installers import calls, changes, drivers, file_hosts, tree

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")

# What restarts Docker: its own restart, and Sysbox's package (which restarts it).
RESTARTS_DOCKER = ("systemctl restart docker", "service docker restart", "apt-get remove -y sysbox-ce")
# Calls that only read.
READS = ("docker inspect", "docker container inspect", "systemctl cat", "systemctl is-active", "dpkg-query", "docker info", "docker version", "docker network ls", "docker network inspect",
         "getent", "id ", "dpkg ")


def sysbox_release(host, version="0.7.1"):
    """Sysbox's GitHub release and its .deb (whose content is `deb`); installing the .deb gives
    sysbox-runc, of that version."""
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\n'
                      'case "$*" in *api.github.com/repos/nestybox/sysbox/releases/latest*) '
                      f'echo \'{{"assets": [{{"browser_download_url": "https://x/sysbox-ce_{version}.linux_amd64.deb"}}]}}\' ;; esac\n'
                      'exit 0\n')
    host.stub("jq", 'exec /usr/bin/jq "$@"\n')
    host.stub("apt-get", f'case "$*" in *sysbox.deb*) cp "{host.stubs}/gpasswd" "{host.stubs}/sysbox-runc"; '
                         f'echo "{version}.linux" >"{host.sysbox}" ;; esac\nexit 0\n')


def deb_sha256():
    return subprocess.run(["sha256sum"], input="deb\n", capture_output=True, text=True).stdout.split()[0]


# --- INST-10 ---------------------------------------------------------------------------------------

def test_inst_10_install_host_refuses_to_run_without_root(host):
    """INST-10: run as a user that is not root, it refuses, and changes nothing."""
    host.cache("2GB")
    before = file_hosts(host)
    done = host.install_host()
    assert done.returncode != 0 and "root" in done.stderr
    assert changes(done) == [] and calls(done, "curl", "docker") == []
    assert file_hosts(host) == before


@pytest.mark.parametrize("user", ["root", "toor"])
def test_INST_10_install_host_for_a_user_whose_uid_is_0_refuses_and_changes_nothing(host, user):
    """INST-10: `--user root`, and another name for uid 0: exit status 1, a message that says to name an ordinary user, and nothing changed, not even the packages: the sandbox's containers
    run as that user (SEC-110)."""
    host.root()
    host.cache("2GB")
    host.without("jq")
    before = file_hosts(host)
    done = host.install_host(user=user)
    assert done.returncode == 1, f"INST-10: exit status {done.returncode}\n{done.stdout}{done.stderr}"
    assert re.search(r"❌ install-host\.sh: .*ordinary user", done.stderr), f"INST-10: {done.stderr}"
    assert changes(done) == [] and file_hosts(host) == before, f"INST-10: it changed something: {changes(done)}"


# --- INST-11 ---------------------------------------------------------------------------------------

def test_inst_11_install_host_installs_what_the_sandbox_needs_for_name(host, tmp_path):
    """INST-11: on a host without git, jq, Docker or Sysbox, and with Docker's build cache too small,
    `sudo ./install-host.sh --user NAME` installs them, sets the build cache up, and sets Docker up for
    NAME (the broker's socket only NAME may open)."""
    host.root()
    host.cache("2GB")
    stash = tmp_path / "stash"
    stash.mkdir()
    shutil.move(host.stubs / "docker", stash / "docker")
    host.without("git", "jq", "sysbox-runc")
    sysbox_release(host)
    (host.stubs / "jq").unlink()  # sysbox_release's jq: missing until apt-get brings it
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\n'
                      'case "$*" in *get.docker.com*) '
                      f'echo \'cp "{stash}/docker" "{host.stubs}/docker"\' ;; '
                      '*api.github.com/repos/nestybox/sysbox/releases/latest*) '
                      'echo \'{"assets": [{"browser_download_url": "https://x/sysbox-ce_0.7.1.linux_amd64.deb"}]}\' ;; esac\n'
                      'exit 0\n')
    host.stub("apt-get", 'for a in "$@"; do case "$a" in '
                         f'git) cp "{host.stubs}/gpasswd" "{host.stubs}/git" ;; '
                         f'jq) ln -s /usr/bin/jq "{host.stubs}/jq" ;; '
                         f'*sysbox.deb) cp "{host.stubs}/gpasswd" "{host.stubs}/sysbox-runc" ;; esac; done\nexit 0\n')
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    for tool in ("git", "jq", "docker", "sysbox-runc"):
        assert (host.stubs / tool).exists(), f"{tool} not installed"
    assert host.keep() == "40GB"
    socket = (host.units / "claude-sandbox-broker.socket").read_text().splitlines()
    assert "SocketUser=svc" in socket and "SocketMode=0600" in socket
    assert "systemctl enable --now claude-sandbox-broker.socket" in done.log


# --- INST-12 ---------------------------------------------------------------------------------------

def test_inst_12_a_pinned_sysbox_is_installed_verified_against_its_hash(host):
    """INST-12: --sysbox-version VERSION --sysbox-sha256 HASH installs that release's .deb where it
    matches HASH, in place of another version; a .deb that does not match is not installed."""
    host.root()
    host.sysbox.write_text("0.6.7.linux")
    sysbox_release(host, "0.7.1")
    bad = host.install_host("--sysbox-version", "0.7.1", "--sysbox-sha256", "0" * 64)
    assert bad.returncode != 0 and "sha256" in bad.stderr
    assert [c for c in calls(bad, "apt-get") if "sysbox" in c] == []
    url = "https://github.com/nestybox/sysbox/releases/download/v0.7.1/sysbox-ce_0.7.1.linux_amd64.deb"
    assert any(c.endswith(url) for c in calls(bad, "curl"))
    good = host.install_host("--sysbox-version", "0.7.1", "--sysbox-sha256", deb_sha256())
    assert good.returncode == 0, good.stdout + good.stderr
    assert [c for c in calls(good, "apt-get install") if c.endswith("sysbox.deb")]
    assert host.sysbox.read_text().strip() == "0.7.1.linux"


# --- INST-144, INST-145, INST-146 -------------------------------------------------------------------

DEFAULT = "10.213.0.0/16"


def network_range(host) -> str | None:
    """The range the Docker broker takes its networks from: `--network-range CIDR` in the command its unit runs."""
    [line] = [ln for ln in (host.units / "claude-sandbox-broker.service").read_text().splitlines() if ln.startswith("ExecStart=")]
    found = re.search(r"--network-range[ =](\S+)", line)
    return found[1] if found else None


def test_INST_144_the_brokers_address_range_is_the_one_given_or_the_one_before_or_the_default(host):
    """INST-144: with no --network-range the broker runs with 10.213.0.0/16; with one, with that; a later run without
    it keeps it, changing nothing; one with another sets that, and the broker running is started again with it."""
    host.root()
    first = host.install_host()
    assert first.returncode == 0, first.stdout + first.stderr
    assert network_range(host) == DEFAULT, f"INST-144: {network_range(host)}"
    given = host.install_host("--network-range", "10.77.0.0/16")
    assert given.returncode == 0, given.stdout + given.stderr
    assert network_range(host) == "10.77.0.0/16"
    assert "systemctl try-restart claude-sandbox-broker.service" in given.log, "INST-144: the broker that runs goes on with the range before"
    before = file_hosts(host)
    kept = host.install_host()
    assert kept.returncode == 0 and network_range(host) == "10.77.0.0/16", f"INST-144: not kept: {network_range(host)}\n{kept.stderr}"
    assert changes(kept) == [] and file_hosts(host) == before, "INST-18: a run that keeps the range changed something"


@pytest.mark.parametrize("cidr", ["10.64.0.0/12", "192.168.240.0/20"])
def test_INST_144_a_range_of_a_12_to_a_20_is_taken(host, cidr):
    """INST-144: the largest and the smallest range there may be."""
    host.root()
    done = host.install_host("--network-range", cidr)
    assert done.returncode == 0, done.stdout + done.stderr
    assert network_range(host) == cidr


def nothing_changed(host, before, done) -> None:
    """The run stopped having changed nothing but the packages it installs: no file of the host's written, no unit
    touched, Docker, Sysbox, its build cache and the docker group as they were."""
    assert done.returncode == 1, f"exit {done.returncode}\n{done.stdout}{done.stderr}"
    assert changes(done) == [], f"it changed: {changes(done)}"
    assert file_hosts(host) == before, "it wrote a file"


EVERYTHING = ("--sysbox-version", "0.7.1", "--remove-from-docker-group")  # what else a run may change (INST-12, INST-14, INST-39: a cache of 2GB)


def to_change(host):
    """A host where a run would change everything it can."""
    host.root()
    host.cache("2GB")
    host.groups.write_text("svc docker")
    host.sysbox.write_text("0.6.7.linux")
    sysbox_release(host, "0.7.1")
    return file_hosts(host)


@pytest.mark.parametrize("cidr", ["10.0.0.0/11", "10.213.0.0/21", "10.213.0.0/28", "10.213.0.0", "2001:db8::/16", "10.300.0.0/16", "10.213.0.0/x"])
def test_INST_145_a_range_that_is_none_stops_it_naming_it_before_it_changes_anything(host, cidr):
    """INST-145, INST-12, INST-14, INST-39: wider than a /12, narrower than a /20, no prefix, IPv6, no address: an
    error message naming the range, exit status 1, and nothing changed."""
    before = to_change(host)
    done = host.install_host("--network-range", cidr, *EVERYTHING)
    nothing_changed(host, before, done)
    assert cidr in done.stderr and "--network-range" in done.stderr, f"INST-145: {done.stderr}"


@pytest.fixture
def routed():
    """`routed(*labels)`: a network of this machine's own Docker, outbound, its labels these, in a range nothing else
    has: (that range, a /16 to /20 around the network's block, the block). This machine has a route to it."""
    real_docker.needed()
    held, name = real_docker.Range(), f"claude-sandbox-route-{secrets.token_hex(3)}"

    def go(*labels):
        real_docker.docker("network", "create", "--subnet", held.first(28), *(x for label in labels for x in ("--label", label)), name)
        return held.cidr, held.first(28)
    yield go
    real_docker.docker("network", "rm", name, check=False)
    held.release()


def test_INST_145_a_range_that_overlaps_a_route_of_the_host_stops_it_naming_both(host, routed):
    """INST-145: this machine has a route into the range (another program's Docker network lies there): an error
    message naming the range and that route, exit status 1, nothing changed. The default route, which every range lies
    in, counts for nothing (the other tests' machine has one)."""
    cidr, block = routed()
    before = to_change(host)
    host.docker(networks=shutil.which("docker"))
    done = host.install_host("--network-range", cidr, *EVERYTHING)
    nothing_changed(host, before, done)
    assert cidr in done.stderr and block in done.stderr, f"INST-145: it names not the range {cidr} and the route {block}: {done.stderr}"


def test_INST_145_the_routes_of_the_sandboxs_own_networks_are_none_of_its_business(host, routed):
    """INST-145: the route is that of a network of the sandbox's own (its owner's label, SEC-105), as on every second
    run while a sandbox runs: it goes on."""
    cidr, _ = routed("claude-sandbox.owner=1001")
    host.root()
    host.docker(networks=shutil.which("docker"))
    done = host.install_host("--network-range", cidr)
    assert done.returncode == 0, done.stdout + done.stderr
    assert network_range(host) == cidr


IN_A_NETWORK_OF_ITS_OWN = """import json, os, subprocess, sys
routes, uid, gid, argv, env, cwd = json.loads(sys.argv[1])
subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
for to in routes:
    subprocess.run(["ip", "route", "add", to, "dev", "lo"], check=True)
os.chroot("/host")
os.chdir(cwd)
os.setgroups([])
os.setgid(gid)
os.setuid(uid)
os.execvpe(argv[0], argv, env)
"""


def install_host_with_routes(host, routes, *args):
    """host.install_host(*args) on a host with these routes and no other but loopback's: this machine's files, as this user, in the
    network of a container without one, so that no route of the machine's is touched."""
    real_docker.needed()
    host.logfile.write_text("")
    how = [routes, os.getuid(), os.getgid(), ["bash", str(REPO / "install-host.sh"), "--user", "svc", *args], host.env(), str(host.tmp)]
    done = subprocess.run(["docker", "run", "--rm", "--network", "none", "--pid", "host", "--cap-add", "NET_ADMIN", "--volume", "/:/host",
                           real_docker.image(), "python3", "-c", IN_A_NETWORK_OF_ITS_OWN, json.dumps(how)],
                          capture_output=True, text=True, timeout=180, check=False, stdin=subprocess.DEVNULL)
    done.log = host.logfile.read_text().splitlines()
    return done


HALVES = ["0.0.0.0/1", "128.0.0.0/1"]  # what a VPN takes all traffic by, the default route left as it is


def test_INST_145_the_two_halves_a_vpn_routes_by_count_for_nothing(host):
    """INST-145: a host with a default route and the routes 0.0.0.0/1 and 128.0.0.0/1: a range in either is taken."""
    host.root()
    for cidr in (DEFAULT, "172.16.0.0/16"):
        done = install_host_with_routes(host, ["default", *HALVES], "--network-range", cidr)
        assert done.returncode == 0, f"INST-145: {cidr}: {done.stdout}{done.stderr}"
        assert network_range(host) == cidr


def test_INST_145_beside_the_two_halves_a_narrower_route_stops_it_and_is_the_one_named(host):
    """INST-145: the same host with a route 10.0.0.0/8 too, in which the range lies: the error message names the range and that
    route, neither of the halves; exit status 1, nothing changed."""
    before = to_change(host)
    done = install_host_with_routes(host, ["default", *HALVES, "10.0.0.0/8"], "--network-range", DEFAULT, *EVERYTHING)
    nothing_changed(host, before, done)
    assert DEFAULT in done.stderr and "10.0.0.0/8" in done.stderr, f"INST-145: it names not the range and the route: {done.stderr}"
    assert not [half for half in HALVES if half in done.stderr], f"INST-145: it names a half: {done.stderr}"


@pytest.mark.parametrize("version", ["27.5.1", "20.10.24", "26.1.5+dfsg1", "19.03.15"])
def test_INST_146_an_older_docker_engine_stops_it_naming_both_versions_before_it_changes_anything(host, version):
    """INST-146, INST-12, INST-14, INST-39: Docker Engine older than 28.0: an error message naming its version and
    28.0, exit status 1, and nothing changed."""
    before = to_change(host)
    host.docker(version=version)
    done = host.install_host(*EVERYTHING)
    nothing_changed(host, before, done)
    assert version in done.stderr and "28.0" in done.stderr, f"INST-146: {done.stderr}"


@pytest.mark.parametrize("version", ["28.0.0", "28.5.2", "29.10.2", "100.0.1"])
def test_INST_146_INST_08_a_docker_engine_from_28_0_on_is_taken(host, version):
    """INST-146, INST-08: 28.0 itself and later ones, their numbers compared as numbers."""
    host.root()
    host.docker(version=version)
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr


def test_INST_146_INST_59_a_broken_manifest_stops_it_before_docker_is_looked_at(host):
    """INST-146, INST-145: after INST-59: a driver's manifest that is none is what it stops with, though Docker is too
    old and the range none."""
    host.root()
    host.docker(version="20.10.24")
    copy = drivers(host, a="{", name="broken")
    done = host.install_host("--network-range", "10.213.0.0/16", root=copy)
    assert done.returncode != 0 and "driver.json" in done.stderr and "20.10.24" not in done.stderr, done.stderr


# --- INST-15 ---------------------------------------------------------------------------------------

def restarts_follow_a_check(done):
    """Each call that restarts Docker comes right after a look at the containers (`docker ps …`) that found none running: nothing
    that changes anything between them (reads aside), or the restart's own package steps. How it is asked is install-host.sh's own."""
    for i, call in enumerate(done.log):
        if not call.startswith(RESTARTS_DOCKER) and not (call.startswith("apt-get install") and call.endswith("sysbox.deb")):
            continue
        before = [c for c in done.log[:i] if not c.startswith(READS)]
        while before and (before[-1].startswith(RESTARTS_DOCKER) or before[-1].startswith("apt-get remove -y sysbox-ce")):
            before.pop()
        assert before and before[-1].startswith(("docker ps", "docker container ls")), f"{call} not right after docker ps: {done.log[:i + 1]}"


def test_inst_15_docker_is_restarted_only_right_after_finding_no_container_running(host):
    """INST-15: the build cache's restart and Sysbox's package (which restarts Docker), each right
    after `docker ps` found nothing running; with containers running, neither."""
    host.root()
    host.cache("2GB")
    host.sysbox.write_text("0.6.7.linux")
    sysbox_release(host, "0.7.1")
    done = host.install_host("--sysbox-version", "0.7.1")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "systemctl restart docker" in done.log and "apt-get remove -y sysbox-ce" in done.log
    restarts_follow_a_check(done)
    host.cache("2GB")
    host.sysbox.write_text("0.6.7.linux")
    host.docker(running="abc123")
    busy = host.install_host("--sysbox-version", "0.7.1")
    assert calls(busy, *RESTARTS_DOCKER) == [] and [c for c in calls(busy, "apt-get") if "sysbox" in c] == []


# --- INST-16 ---------------------------------------------------------------------------------------

def test_inst_16_install_host_touches_no_home_directory(host):
    """INST-16: root's HOME and NAME's home (with a user unit of a driver in it) are as they were,
    after a run that sets everything up."""
    host.root()
    host.cache("2GB")
    host.groups.write_text("svc docker")
    (host.home / ".config").mkdir(parents=True)
    (host.home / ".config/kept").write_text("root's\n")
    user_units = host.svc_home / ".config/systemd/user"
    user_units.mkdir(parents=True)
    (user_units / "b.service").write_text("[Service]\nExecStart=/x\n")
    (host.svc_home / ".local/bin").mkdir(parents=True)
    copy = drivers(host, name="root-copy")
    before = {**tree(host.home), **tree(host.svc_home)}
    done = host.install_host("--remove-from-docker-group", root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.keep() == "40GB"
    assert {**tree(host.home), **tree(host.svc_home)} == before


# --- INST-108 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("pinned", [False, True], ids=["missing", "another version than the pinned one"])
def test_inst_108_sysbox_is_left_as_it_is_under_running_containers_said_and_the_run_goes_on(host, pinned):
    """INST-108: containers running when Sysbox would be installed: Sysbox is left as it is, that is
    said, and the run goes on to what follows (the build cache, the broker)."""
    host.root()
    host.cache("2GB")
    if pinned:
        host.sysbox.write_text("0.6.7.linux")
    else:
        host.without("sysbox-runc")
    sysbox_release(host, "0.7.1")
    host.docker(running="abc123")
    done = host.install_host(*(["--sysbox-version", "0.7.1"] if pinned else []))
    assert [c for c in calls(done, "apt-get") if "sysbox" in c] == []
    assert "containers are running" in done.stderr and "Sysbox is left as it is" in done.stderr
    assert (host.units / "claude-sandbox-broker.socket").exists()  # gone on
    assert done.returncode == 0, done.stdout + done.stderr


# --- INST-18 ---------------------------------------------------------------------------------------

def test_inst_18_a_second_run_with_the_same_arguments_changes_nothing(host):
    """INST-18: everything set up the first time (packages, Docker, Sysbox pinned, the build cache,
    the broker); a second run with the same arguments calls
    nothing that changes anything and leaves every file it wrote as it was."""
    host.root()
    host.cache("2GB")
    host.without("jq", "sysbox-runc")
    sysbox_release(host, "0.7.1")
    (host.stubs / "jq").unlink()
    host.stub("apt-get", f'case "$*" in *sysbox.deb*) cp "{host.stubs}/gpasswd" "{host.stubs}/sysbox-runc"; '
                         f'echo "0.7.1.linux" >"{host.sysbox}" ;; '
                         f'*" jq"*) ln -s /usr/bin/jq "{host.stubs}/jq" ;; esac\nexit 0\n')
    copy = drivers(host, name="root-copy")
    args = ("--sysbox-version", "0.7.1", "--sysbox-sha256", deb_sha256(), "--remove-from-docker-group")
    first = host.install_host(*args, root=copy)
    assert first.returncode == 0, first.stdout + first.stderr
    assert (host.units / "claude-sandbox-broker.socket").exists() and host.keep() == "40GB"
    before = file_hosts(host)
    again = host.install_host(*args, root=copy)
    assert again.returncode == 0, again.stdout + again.stderr
    assert changes(again) == [] and calls(again, "curl") == []
    assert file_hosts(host) == before


# --- STK-18 ----------------------------------------------------------------------------------------

def users(host, **uids) -> None:
    """The host's users, each by name and by uid, as `id` and `getent` say them; no other is there but root."""
    ids = "".join(f"""  "-u {name}"|"-g {name}"|"-u -- {name}"|"-g -- {name}") echo {uid} ;;\n  "-nu {uid}"|"-un {uid}"|"-un -- {uid}") echo {name} ;;\n  {name}|{uid}) echo "uid={uid}({name})" ;;\n""" for name, uid in uids.items())
    host.stub("id", f'case "$*" in\n  -u|"-u root"|"-g root") echo 0 ;;\n  -un) echo root ;;\n  -nG*) cat "{host.groups}" ;;\n{ids}  *) exit 1 ;;\nesac\n')
    rows = "".join(f'  "passwd {name}"|"passwd {uid}") echo "{name}:x:{uid}:{uid}::{host.svc_home}:/bin/sh" ;;\n' for name, uid in uids.items())
    host.stub("getent", f'case "$*" in\n{rows}  *) exit 2 ;;\nesac\n')


def replaces(done) -> list:
    """The lines that warn that somebody's sandbox no longer works."""
    return [line for line in done.stderr.splitlines() if "install-host.sh:" in line and "no longer works" in line]


def test_STK_18_it_warns_where_it_takes_another_users_sandbox_away_and_goes_on(host):
    """STK-18: the first run on a host, and each more for the same user: no warning. Then one for another user: exit status 0, a warning on standard error that names the user of before and the new one, and the compose file is the new one's; run for that one again: none. Then, the user of before
    being no more on the host, their stack is replaced all the same, the warning naming the uid."""
    users(host, nina=1001, otto=1002, uwe=1003)
    for n in range(2):
        done = host.install_host(user="nina")
        assert done.returncode == 0 and replaces(done) == [], f"STK-18: run {n + 1} for the same user: {done.stderr}"
    done = host.install_host(user="otto")
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(said := replaces(done)) == 1 and "nina" in said[0] and "otto" in said[0], f"STK-18: not said that nina's sandbox no longer works: {done.stderr}"
    assert '"1002:1002"' in (host.compose / "compose.yml").read_text(), "STK-18: it did not go on"
    assert replaces(host.install_host(user="otto")) == []
    users(host, uwe=1003)
    done = host.install_host(user="uwe")
    assert done.returncode == 0 and '"1003:1003"' in (host.compose / "compose.yml").read_text(), done.stdout + done.stderr
    assert len(said := replaces(done)) == 1 and "1002" in said[0], f"STK-18: a user that is no more: {done.stderr}"


# --- INST-154 ---------------------------------------------------------------------------------------

def test_INST_154_a_first_install_that_was_cut_short_is_made_whole_by_the_next_run(host):
    """INST-154: on a host with nothing of the sandbox's install-host.sh is killed once it has put its first file, its second and so on in place, so that root's copy of the broker
    may lack a part of it: the next run goes on, exit status 0, and all is there. On a real host, of an installation that is there: test_stack_docker_restart.py."""
    host.root()
    real = os.path.realpath(host.system / "mv")
    cut = []
    for n in range(1, 12):
        for folder in (host.broker, host.compose):
            shutil.rmtree(folder, ignore_errors=True)
        for unit in host.units.iterdir():
            unit.unlink()
        count = host.tmp / "moved"
        count.write_text("")
        host.stub("mv", f'"{real}" "$@" || exit\necho x >>"{count}"\n[ "$(wc -l <"{count}")" != {n} ] || kill -9 $PPID\n')
        if host.install_host().returncode == 0:
            break
        cut.append(sorted(p.name for p in host.broker.iterdir()) if host.broker.exists() else [])
        (host.stubs / "mv").unlink()
        done = host.install_host()
        assert done.returncode == 0, f"INST-154: cut short with {cut[-1]} in {host.broker}: {done.stderr[-1500:]}"
        assert {"broker.py", "stack.py"} <= {os.path.basename(path) for path in tree(host.broker)}, f"INST-154: cut short with {cut[-1]}"
    assert [names for names in cut if "broker.py" in names or "stack.py" in names], f"the check itself: it was never cut short between two files: {cut}"


# --- SECURITY.md: INST-13, INST-14 -----------------------------------------------------------------

def test_inst_13_install_host_does_not_put_name_in_the_docker_group(host):
    """INST-13: where systemd runs, NAME reaches Docker through the broker, its socket NAME's
    alone; NAME is not added to the docker group."""
    host.root()
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "usermod", "gpasswd") == [] and host.groups.read_text().split() == ["svc"]
    socket = (host.units / "claude-sandbox-broker.socket").read_text().splitlines()
    assert "SocketUser=svc" in socket and "SocketMode=0600" in socket


def test_inst_14_remove_from_docker_group_takes_name_out_of_it(host):
    """INST-14: with --remove-from-docker-group, NAME is taken out of the docker group; without it,
    left in it."""
    host.root()
    host.groups.write_text("svc docker")
    host.stub("gpasswd", f'[ "$1 $2 $3" = "-d svc docker" ] && echo svc >"{host.groups}"\n')
    kept = host.install_host()
    assert kept.returncode == 0 and calls(kept, "gpasswd") == []
    done = host.install_host("--remove-from-docker-group")
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.groups.read_text().split() == ["svc"]


# --- SECURITY.md: INST-17 --------------------------------------------------------------------------

def test_inst_17_install_host_needs_nothing_from_the_checkouts_environment(host, tmp_path):
    """INST-17: run from a copy without the checkout's environment (no .venv, no uv), with Python's
    variables pointing at code NAME could write (PYTHONPATH, PYTHONSTARTUP, a module in the
    directory it is run from): it sets the host up with the system's `python3 -I`, and runs none of it."""
    host.root()
    host.cache("2GB")
    host.without("uv")
    checkout = drivers(host, name="svc-checkout")
    copy = tmp_path / "root-copy"
    copy.mkdir()
    for name in ("install-host.sh", "src"):
        (copy / name).symlink_to(REPO / name)
    (copy / "drivers").symlink_to(checkout / "drivers")
    planted = tmp_path / "planted"
    planted.mkdir()
    ran = tmp_path / "ran"
    for module in ("sitecustomize", "usercustomize", "json", "pathlib", "argparse", "re"):
        (planted / f"{module}.py").write_text(f"open({str(ran)!r}, 'a').write({module!r} + '\\n')\n")
    done = host.install_host(root=copy, cwd=planted,
                             env={"PYTHONPATH": str(planted), "PYTHONSTARTUP": str(planted / "json.py"),
                                  "PYTHONUSERBASE": str(planted), "VIRTUAL_ENV": str(planted)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert not ran.exists(), ran.read_text()
    assert host.keep() == "40GB"
    assert not (copy / ".venv").exists()
    service = (host.units / "claude-sandbox-broker.service").read_text()
    assert " -I " in next(line for line in service.splitlines() if line.startswith("ExecStart="))


# --- SECURITY.md: INST-81 -------------------------------------------------------------------------

def test_inst_81_install_host_runs_no_drivers_code_as_root(host, tmp_path):
    """INST-81: none of its own copy's drivers' install hooks, nor any other file of a driver, runs."""
    host.root()
    ran = tmp_path / "driver-code-ran"
    mark = f'echo "$0" >>"{ran}"\n'
    copy = drivers(host, a_hook=mark, name="root-copy")
    for f in (copy / "drivers").rglob("*.sh"):
        f.write_text(f"#!/bin/sh\n{mark}")
    done = host.install_host(root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not ran.exists(), ran.read_text()
