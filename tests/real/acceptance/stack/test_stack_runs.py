"""What a run's own containers are and have, on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, the run started as every driver starts it), for step 2 of part 4.3b2 of stage 4: REQUIREMENTS.md › The sandbox
service: SBX-32; › The runs' networks: NET-01, NET-04, NET-09; › Service daemons: SVC-08; › The services' containers: STK-07, STK-11; › A run's plan: USR-15, USR-16, USR-18; SECURITY.md: SEC-28, SEC-107, SEC-110, SEC-111, SEC-116, SEC-117. How they end:
test_stack_runs_end.py.

One run is up for the whole file, which the tests look at from the outside, as Docker has it, and from the inside of its containers; none changes it. Pinned from ARCHITECTURE.md (What a run's containers are handed): the containers' names, by the session; the secret of each at
/run/claude-sandbox and its keys; the plan's directory /tmp/plan of the executor; the labels `claude-sandbox.kind`, `.run` and `.session`."""
import json
import shlex

import pytest

from acceptance import stack_host
from acceptance.services import ADDRESSES, PORTS, addresses
from acceptance.stack_host import GID, HOME_STATE, INSIDE, NAME, STATE, UID, Up, confined, images, kept, token
from acceptance.stack_stub import RUNS_IMAGE
from real.acceptance.stack.stack_runs import TOKEN, Runs, container, inside, lay_out, names, secret_of, token_of

AUTHORITY = "an authority of the runs' host"  # one that this host trusts, and nobody else (STK-16)
CODE = "/opt/claude-sandbox"  # ARCHITECTURE.md, The host image
SECRET = "/run/claude-sandbox"
# What the run is started with besides the user's own environment: what the image's own is to win over (USR-16), and what the run is to have of it.
GIVEN = {"OF_THE_RUN": "a value of the run's", "SSL_CERT_FILE": "/of/the/users.pem", "AGENT_DIR": "/of/the/user", "PLUGIN_DIR": "/of/the/user", "SANDBOX_SERVICE_TOKEN": "driver." + "0" * 64}


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        h.sh(f"openssl req -x509 -newkey rsa:2048 -nodes -keyout /root/ca.key -out /usr/local/share/ca-certificates/its.crt -days 3 -subj \"/CN={AUTHORITY}\" 2>/dev/null; update-ca-certificates >/dev/null 2>&1")
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        h.installed = h.install()
        h.runs, h.one = Runs(h), None
        yield h
    finally:
        h.close()


@pytest.fixture
def one(host):
    """`one()`: the run of the file, up; its first use brings it up."""
    up = Up(host)

    def go():
        assert up.installed.status == 0
        if host.one is None:
            host.one = host.runs.start(env=GIVEN)
            host.one.up()
        assert host.one.get()["exit"] is None, f"the file's run did not come up, or is over: {host.one.said()[-2500:]}"
        return host.one
    return go


def own(host, s) -> dict:
    """{kind: the run's own container of that kind, as Docker has it}."""
    return {"run": container(host, s.own), "executor": container(host, s.executor)}


# --- SBX-32: the two containers ----------------------------------------------------------------------------------------------------------------------------------------

def test_SBX_32_a_run_has_a_container_of_its_own_and_one_of_its_executors_of_the_runs_image(host, one):
    """SBX-32, JOB-02, STK-07: once a run is up there run, beside its agent's container, one named by the session for the run and one for its executor, both from the image `claude-sandbox-runs`, by its ID; their labels say of what kind, whose run's and which
    session's they are; neither is one of the stack's, and Docker starts neither again by itself."""
    s = one()
    image = images(host)[RUNS_IMAGE]
    for kind, c in own(host, s).items():
        labels = c["Config"]["Labels"]
        assert c["State"]["Running"] and c["Image"] == image, f"SBX-32: {c['Name']}: {c['State']['Status']}, of {c['Image']}, not of {image}"
        assert (labels.get("claude-sandbox.kind"), labels.get("claude-sandbox.session")) == (kind, s.id) and str(labels.get("claude-sandbox.run", "")).startswith(s.run), f"SBX-32: {labels}"
        assert "com.docker.compose.project" not in labels, f"SVC-38: {c['Name']} is the stack's"
        assert c["HostConfig"]["RestartPolicy"]["Name"] in ("", "no"), f"SBX-32: Docker starts {c['Name']} again: {c['HostConfig']['RestartPolicy']}"
    assert set(names(host)) == {*(f"claude-sandbox-{n}-1" for n in host.services), s.own, s.executor, s.agent}, f"SBX-32: {names(host)}"


def test_SBX_32_nothing_of_a_run_is_a_process_of_the_host_beside_its_containers(host, one):
    """SBX-32, SVC-38: no holder, no run's process and no run's executor is a process of NAME's systemd, nor is anything else of the sandbox's (INST-158), and each process of a run's is in one of the run's containers."""
    s = one()
    listed = host.sh("systemctl --user list-units --type=scope,service --state=running --no-legend --plain", user=NAME).splitlines()
    assert not [line for line in listed if line.split()[0].startswith(("run-", "claude-sandbox"))], f"SBX-32: {listed}"
    inner = {pid for c in names(host) for pid in host.run(f"docker top {shlex.quote(c)} -eo pid").said.split()[1:]}
    holding = {line.split(None, 1)[0]: line for line in host.sh("ps -eo pid,args --no-headers").splitlines() if s.id in line or "holder.py" in line or "driver/host/__main__.py" in line}
    outside = {line for pid, line in holding.items() if pid not in inner and "ps -eo" not in line}
    assert not outside, f"SBX-32: on the host itself: {outside}"
    running = " ".join(host.sh(f"docker top {s.own} -eo pid,args").splitlines()[1:])
    assert f"{CODE}/src/interfaces/driver/host/__main__.py" in running, f"SBX-32: the run's process is not in the run's container: {running}"


def test_SEC_110_SEC_107_the_runs_own_containers_are_NAMEs_with_nothing_to_gain(host, one):
    """SEC-110, SEC-107, STK-11: a run's container and its executor's run as NAME, with no capability and none to be had, a read-only root, and nothing to write to but /tmp; each forwards nothing and checks a packet's source on every
    network it is on; Docker's own log is that of each, not the journal."""
    s = one()
    for name in (s.own, s.executor):
        c = confined(host, name, [])
        assert c["HostConfig"]["LogConfig"]["Type"] in ("local", "json-file"), f"STK-11: {c['HostConfig']['LogConfig']}"


# --- SEC-111, SEC-116, SEC-117: what each is handed --------------------------------------------------------------------------------------------------------------------------

def test_SEC_111_SVC_13_what_a_runs_containers_have_mounted_is_their_secret(host, one):
    """SEC-111, SEC-117, SVC-13, STK-40, STK-16 (ARCHITECTURE.md, What a run's containers are handed): of the host a run's container and its executor's have each their own secret mounted, and what root's program hands every container, /etc/passwd and the certificate authorities, read-only, and nothing else; no container but the sandbox service's has the broker's socket or its directory, and none Docker's."""
    s = one()
    run, executor = ({m["Destination"]: m for m in own(host, s)[kind]["Mounts"] if m["Type"] != "tmpfs"} for kind in ("run", "executor"))
    for kind, its in (("the run's container", run), ("the executor's", executor)):
        others = [at for at in its if at not in (SECRET, "/etc/passwd", "/etc/group") and not at.startswith(("/etc/ssl/", "/usr/local/share/ca-certificates"))]
        assert SECRET in its and not others and not [at for at, m in its.items() if m["RW"]], f"SEC-111, SEC-117: {kind} has mounted {its}"
    holds = {name: c for name in names(host) if (c := [m["Destination"] for m in container(host, name)["Mounts"] if m["Destination"] == "/run/claude-sandbox" and "broker" in
                                                       host.run(f"docker exec {name} ls /run/claude-sandbox").said or "docker.sock" in m["Source"]])}
    assert set(holds) == {"claude-sandbox-sandbox-1"}, f"SEC-111: the broker's socket, or Docker's, is in {holds}"


def everywhere(host, name: str) -> str:
    """All a container's processes may read that could hold a secret: the environment of each, the files in /run and /tmp, each from a line of its own: a token that began at another file's last word would not be told for one."""
    return host.docker("exec", name, "sh", "-c", "cat /proc/[0-9]*/environ /proc/[0-9]*/cmdline 2>/dev/null | tr '\\0' '\\n'; find /run /tmp '(' -type f -size -1000k -o -type l ')' -exec sh -c 'for f; do cat \"$f\"; echo; done' _ {} + 2>/dev/null; true")


def test_SEC_116_the_drivers_token_is_in_the_runs_container_alone(host, one):
    """SEC-116, SBX-32: the secret of the run's container holds the driver's token (`driver`) and the holder's of this session (`holder`), the executor's its own (`token`); of the driver's, the holder's and the stack's executor's tokens neither the executor's container nor the agent's has one, in
    a file or in a process's environment; the agent's has that of `container@<run>` and no other (SBX-36), which neither of the other two has; no container's definition has any, which whoever may ask Docker reads."""
    s = one()
    driver, holder = token(host, "driver"), f"holder@{s.id}"
    run, executor = secret_of(host, s.own), secret_of(host, s.executor)
    assert run["driver"].strip() == driver and token_of(run["holder"]) == [holder], f"SBX-32: {sorted(run)}: {token_of(json.dumps(run))}"
    [mine] = token_of(executor["token"])
    assert mine.startswith(f"executor@{s.run}"), f"SBX-32: {mine}"
    has = {name: set(token_of(everywhere(host, name))) for name in (s.executor, s.agent)}
    assert has[s.executor] >= {mine}, "the check itself: the executor's own token is not found"
    for name, tokens in has.items():
        wrong = {t for t in tokens if t in ("driver", "executor") or t.startswith("holder@") or "@" in t and not t.partition("@")[2].startswith(s.run)}
        wrong |= {t for t in tokens if t.startswith("container@")} if name != s.agent else set()
        assert not wrong, f"SEC-116: {name} has the tokens of {wrong}"
    of = container(host, s.own)["Config"]["Labels"]["claude-sandbox.run"]
    assert has[s.agent] == {f"container@{of}"}, f"SEC-116, SBX-36: the agent's container has the tokens of {has[s.agent]}"
    for name in names(host):
        assert not (found := token_of(json.dumps(container(host, name)))), f"SEC-116: the definition of {name} has the tokens of {found}"


def test_SEC_117_the_plans_files_are_in_the_executors_container_alone(host, one):
    """SEC-117, USR-03, SEC-23: the login the run's plan names is in the executor's container, where the variables of the plan lead its hooks to it, under /tmp/plan; the run's own container has of the plan its `run`, `paths` and `user` and none of its files, and neither it nor the agent's
    holds the login anywhere; nor does the run's directory on the host."""
    s = one()
    seen = s.probe()
    assert [path for path, text in seen["files"].items() if TOKEN in text and path.startswith("/tmp/plan/")], f"SEC-117: the hook finds the login in none of its plan's files: {sorted(seen['files'])}"
    plan = json.loads(secret_of(host, s.own)["plan"])
    assert {"run", "paths", "user"} == set(plan), f"SEC-117: the plan in the run's container has {sorted(plan)}"
    assert TOKEN in everywhere(host, s.executor), "the check itself: the login is not found in the executor's container"
    for name in (s.own, s.agent):
        assert TOKEN not in everywhere(host, name), f"SEC-117: the login is in {name}"
    left = host.sh(f"grep -rl {TOKEN} {HOME_STATE} {kept(STATE)} 2>/dev/null; true").split()
    left = [path for path in left if "/credentials/authentications/" not in path]  # where the credentials service keeps what the user has entered (AUTH-01)
    assert left and all(s.id in path for path in left), f"SEC-117: on the host the login lies outside the secrets of this session: {left}"


# --- USR-16, USR-18, SEC-28: the environment -------------------------------------------------------------------------------------------------------------------------------------

def test_USR_16_the_images_own_places_win_over_the_runs_environment_and_the_rest_is_the_runs(host, one):
    """USR-16, STK-07, SEC-28, SVC-71: what a hook finds: PATH, HOME, AGENT_DIR, the certificates' variables and the services' addresses as the runs' image and the run's networks have them, whatever the environment the run was started with says; a variable of the user's own is
    handed on; the code that runs is the image's."""
    s = one()
    seen = s.probe()["env"]
    image = dict(e.split("=", 1) for e in json.loads(host.docker("image", "inspect", RUNS_IMAGE))[0]["Config"]["Env"])
    assert seen["PATH"] == image["PATH"] and seen["HOME"] == INSIDE and seen["OF_THE_RUN"] == GIVEN["OF_THE_RUN"], f"USR-16: {seen}"
    assert seen["SSL_CERT_FILE"] == image["SSL_CERT_FILE"] and seen["REQUESTS_CA_BUNDLE"] == image["REQUESTS_CA_BUNDLE"], f"USR-16, STK-16: {seen['SSL_CERT_FILE']}"
    assert seen["AGENT_DIR"] == f"{CODE}/agents/claude" and seen["PLUGIN_DIR"] == f"{CODE}/plugins/probe", f"USR-16, SEC-28: {seen['AGENT_DIR']}, {seen['PLUGIN_DIR']}"
    found = addresses(seen[ADDRESSES])
    assert found and all(found[n] == (n, PORTS[n]) for n in found) and {"sandbox", "credentials", "plugin-data", "credproxy", "agent"} <= set(found), f"SVC-71: {seen[ADDRESSES]}"
    assert seen.get("SANDBOX_SERVICE_TOKEN") != GIVEN["SANDBOX_SERVICE_TOKEN"]


def test_USR_18_a_run_whose_environment_names_certificates_is_told_what_counts(host, one):
    """USR-18: the run was started with SSL_CERT_FILE set: its user is warned, naming the variable, that the run's host side goes by the host's system store as ./install.sh last found it; the run goes on."""
    said = one().said()
    assert "SSL_CERT_FILE" in said and "install.sh" in said, f"USR-18: {said[-2500:]}"


@pytest.mark.parametrize("name, value", [("HTTPS_PROXY", "http://127.0.0.1:3128"), ("https_proxy", "http://localhost:3128"), ("HTTP_PROXY", "http://proxy.localhost:3128"), ("ALL_PROXY", "socks5://[::1]:1080"), ("all_proxy", "http://user:hunter2@127.8.9.1:3128")])
def test_USR_15_a_run_that_points_at_the_hosts_loopback_is_refused_with_what_to_do(host, name, value):
    """USR-15: a proxy on the host's loopback in the environment a run is started with: the driver interface starts none, naming the variable, the address, `host.docker.internal` and Docker's bridge; no password of it is said; no container is there, no session is kept."""
    before = names(host), set(host.runs.sessions())
    said = host.runs.refused(**{name: value})
    address = value.rpartition("@")[2].partition("://")[2] or value.rpartition("@")[2]
    assert name in said and address.rpartition(":")[0].strip("[]") in said and "host.docker.internal" in said and "bridge" in said, f"USR-15: {said}"
    assert "hunter2" not in said, f"USR-15: a password is said: {said}"
    assert (names(host), set(host.runs.sessions())) == before


@pytest.mark.parametrize("which", ["own", "executor"])
def test_STK_40_STK_16_a_runs_container_finds_itself_to_be_sandbox_and_trusts_the_hosts_store(host, one, which):
    """STK-40, STK-16, USR-16: in the run's container and in its executor's NAME's uid is a user `sandbox` with /home/sandbox, and Python checks a server against the authorities of the host's store, this host's own among them, whatever the run's environment names."""
    said = inside(host, getattr(one(), which), """if True:
        import json, os, pwd, ssl
        me = pwd.getpwuid(os.getuid())
        print(json.dumps({"me": [me.pw_name, me.pw_uid, me.pw_gid, me.pw_dir], "trusts": [dict(p for r in c["subject"] for p in r).get("commonName", "") for c in ssl.create_default_context().get_ca_certs()]}))""")
    assert said["me"] == ["sandbox", UID, GID, INSIDE], f"STK-40: {said['me']}"
    assert AUTHORITY in said["trusts"] and len(said["trusts"]) > 50, f"STK-16: {len(said['trusts'])} authorities, the host's own not among them"


# --- NET-01, NET-04, NET-09: who is on which network ----------------------------------------------------------------------------------------------------------------------------------

REACHES = """import json, socket, sys
said = {}
for one in sys.argv[1:]:
    host, _, port = one.rpartition(":")
    try:
        with socket.create_connection((host, int(port)), 5):
            said[one] = True
    except OSError as e:
        said[one] = str(e)
print(json.dumps(said))"""


def members(host, network: str) -> set:
    return {c["Name"] for c in json.loads(host.docker("network", "inspect", network))[0]["Containers"].values()}


def test_NET_01_the_runs_own_network_has_the_run_its_executor_and_every_service_and_nobody_else(host, one):
    """NET-01, SVC-71: the run's container is on one network; on it are it, the run's executor's container and each service's, and no other container; from both each service answers under its name, at its manifest's port. The network is this session's by its label."""
    s = one()
    both = own(host, s)
    on = set(both["run"]["NetworkSettings"]["Networks"])
    assert len(on) == 1, f"NET-01: the run's container is on {on}"
    [network] = on
    assert members(host, network) == {s.own, s.executor, *(f"claude-sandbox-{n}-1" for n in PORTS)}, f"NET-01: on {network} are {members(host, network)}"
    assert json.loads(host.docker("network", "inspect", network))[0]["Labels"].get("claude-sandbox.session") == s.id
    for name in (s.own, s.executor):
        said = inside(host, name, REACHES, *(f"{n}:{p}" for n, p in PORTS.items()))
        assert all(v is True for v in said.values()), f"NET-01: from {name}: {said}"


@pytest.fixture
def outside(host):
    """A server of the host's on every address of it: its port; and the host's address on its way out."""
    host.sh("systemd-run --quiet --unit cs-test-outside python3 -I -m http.server 9555 --bind 0.0.0.0 --directory /var/empty 2>/dev/null || systemd-run --quiet --unit cs-test-outside python3 -I -m http.server 9555 --bind 0.0.0.0 --directory /etc/docker")
    assert host.until(lambda: host.run("timeout 2 bash -c '</dev/tcp/127.0.0.1/9555'").status == 0, 30), "the check itself: the host's server does not listen"
    yield f"{host.sh('hostname -I').split()[0]}:9555"
    host.run("systemctl stop cs-test-outside; systemctl reset-failed cs-test-outside")


def test_NET_04_NET_09_the_executor_has_a_way_out_of_its_own_and_the_runs_container_none(host, one, outside):
    """NET-04, NET-09, RTM-08: the executor's container is on a second network, where it is alone, and reaches the host's address on the way out, and the host as host.docker.internal; the run's container reaches neither, by address or by name, nor the executor's other address. The agent's
    container shares no network with either."""
    s = one()
    both = own(host, s)
    nets = {kind: {n: e["IPAddress"] for n, e in c["NetworkSettings"]["Networks"].items()} for kind, c in both.items()}
    [out] = set(nets["executor"]) - set(nets["run"])
    assert members(host, out) == {s.executor}, f"NET-04: on the executor's way out are {members(host, out)}"
    asks = (outside, "host.docker.internal:9555")
    assert inside(host, s.executor, REACHES, *asks) == dict.fromkeys(asks, True), "NET-04, NET-09: the executor has no way out"
    said = inside(host, s.own, REACHES, *asks, "1.1.1.1:443")
    assert all(v is not True for v in said.values()), f"NET-04: the run's container has a way out: {said}"
    agents = set(container(host, s.agent)["NetworkSettings"]["Networks"])
    assert not agents & {*nets["run"], *nets["executor"]}, f"NET-01: the agent's container is on {agents}"


# --- SVC-08: a service that is away ------------------------------------------------------------------------------------------------------------------------------------------------------------

AWAY = """import json, sys, time
sys.path.insert(0, "/opt/claude-sandbox/src")
from interfaces.service.host.client import Client
token = open("/run/claude-sandbox/" + sys.argv[1]).read().strip()
began = time.monotonic()
try:
    said = Client("poll", token).call("ping")
except Exception as e:
    said = str(e)
print(json.dumps([time.monotonic() - began, said]))"""


@pytest.mark.parametrize("which", ["driver", "token"], ids=["the run's container", "its executor's"])
def test_SVC_08_a_client_in_a_runs_containers_waits_30_s_and_says_where_to_look(host, one, which):
    """SVC-08: while a service is away a client in the run's container, or its executor's, tries for 30 s, where one on the host gives up after 10; then it fails, naming the service, the address under its name and the two commands."""
    s = one()
    host.docker("stop", "claude-sandbox-poll-1")
    try:
        # The host's Python has not the packages; the image's own has.
        name = s.own if which == "driver" else s.executor
        done = host.run(shlex.join(["docker", "exec", "-i", name, "/opt/venv/bin/python", "-", which]), input=AWAY)
        assert done.status == 0, done.said
        took, said = json.loads(done.said)
        assert took >= 25 and f"poll:{PORTS['poll']}" in said and "systemctl status claude-sandbox-stack.service" in said and "sudo journalctl -t claude-sandbox-poll" in said, f"SVC-08: after {took:.0f} s: {said}"
    finally:
        assert "result" in host.ask("stack.restart", container="poll")
