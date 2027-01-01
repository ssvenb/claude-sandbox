"""gcp-vm's broker, the first process of a plugin's in a container of its own, on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, runs started as every driver starts them), for step 4 of part 4.4 of stage 4: REQUIREMENTS.md › Plugins › gcp-vm: VM-55,
VM-58, VM-61, VM-76, VM-81, VM-116, VM-117, VM-122; › The sandbox service: SBX-14, SBX-26, SBX-38, SBX-39; › A run's plan: USR-14; › Logging: LOG-25; SECURITY.md: SEC-71, SEC-73, SEC-82, SEC-115, VM-59, VM-101. What the broker does with Compute Engine, call by call: plugins/gcp-vm/tests/acceptance.

No real Google is asked anything. On the test's host, at an address of its own that is not loopback's, a program (GOOGLE) stands in for its security token service and for Compute Engine (plugins/gcp-vm/tests/fake_gce.py's project), and as the proxy of the run for every other address, which it refuses. A VM it is asked for is a
container of the host's with OpenSSH's server in it, in which it runs the VM's startup script, as Google's guest agent does, and whose host keys it publishes: so the broker's logins and the agent's `ssh gcp` are real ones. Where the broker looks for the two is what its tests have always told it by
(GCP_VM_API, GCP_VM_SSH_PORT); its Google token it gets with Google's own library, by an uploaded key of the service account's that names the stand-in as its token server. On the sandbox's own identity, which asks Google itself: test_stack_plugin_processes.py.

The agent's container is a small image's with the ssh client and what the real one has of the plugins and of the core's container half, at the same places."""
import hashlib
import json
import re
import shlex

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from acceptance import stack_host
from acceptance.stack_host import HOME_STATE, NAME, SETTINGS, STATE, Up, answering, images, kept
from acceptance.stack_stub import RUNS_IMAGE
from real.acceptance.stack.stack_runs import RECIPE, TOKEN, Runs, Session, container, ended, lay_out, names, project, secret_of, token_of
from real.acceptance.stack.test_stack_runs import everywhere, members

HERE, SSH = 9777, 2222  # the ports of GOOGLE, and of the VM's SSH, on the test's host
ACCOUNT = "vms@p.iam.gserviceaccount.com"
AGENTS = RECIPE.replace("\nENTRYPOINT", """
RUN apk add --no-cache openssh-client jq && ln -s /opt/plugins/gcp-vm/bin/gcp /usr/local/bin/gcp
COPY agents /opt/agents
COPY plugins /opt/plugins
COPY src /usr/local/lib/sandbox
ENTRYPOINT""", 1)
ENTRIES = ("vms", "lapsed", "bare")  # each the authentication of a project group and a project of its name: with a key of the account's, with a login that Google does not take any more, and without a credential, the sandbox being registered nowhere
VM = """FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssh-server sudo && mkdir -p /run/sshd
CMD ["/usr/sbin/sshd", "-D", "-e"]
"""
GOOGLE = r'''
import base64, hashlib, http.server, json, os, subprocess, sys, threading, urllib.parse
sys.path.insert(0, sys.argv[1] + "/plugins/gcp-vm/tests")
import fake_gce
address, port, lifetime = sys.argv[2], int(sys.argv[3]), 230  # a token of so few seconds Google's library takes for good for five: it is minted anew all the time
state, known, lock = fake_gce.GceState(address), {"subjects": [], "refused": [], "bearers": []}, threading.Lock()
known["hold"] = False

def docker(*args, **how):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True, **how).stdout

insert = state._insert
def made(body, zone):
    subprocess.run(["docker", "rm", "--force", "of-google"], capture_output=True)
    docker("run", "--detach", "--name", "of-google", "--publish", f"{address}:%d:22" % SSH, "claude-sandbox-test-vm")
    script = next(i["value"] for i in body["metadata"]["items"] if i["key"] == "startup-script")
    docker("exec", "-i", "of-google", "bash", "-s", input=script)
    keys = docker("exec", "of-google", "sh", "-c", "cat /etc/ssh/ssh_host_*_key.pub")
    state.hostkeys = [" ".join(line.split()[:2]) for line in keys.splitlines()]
    return insert(body, zone)
state._insert = made

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def said(self, status, answer):
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_CONNECT(self):
        known["refused"].append(self.path)
        self.said(403, {})

    def any(self):
        url = urllib.parse.urlparse(self.path)
        text = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if url.netloc and url.netloc != f"{address}:{port}":
            known["refused"].append(self.path)
            return self.said(403, {})
        if url.path == "/state":
            return self.said(200, {**known, "calls": state.calls, "instances": state.instances})
        if url.path == "/hold":
            known["hold"] = True
            return self.said(200, {})
        if url.path == "/token":  # a service account's key: who signed the assertion, whose signature is not looked at here
            its = dict(urllib.parse.parse_qsl(text))["assertion"].split(".")[1]
            subject = json.loads(base64.urlsafe_b64decode(its + "=" * (-len(its) % 4)))["iss"]
            known["subjects"].append(subject)
            return self.said(200, {"access_token": "ya29.for-" + hashlib.sha256(subject.encode()).hexdigest()[:24], "issued_token_type": "urn:ietf:params:oauth:token-type:access_token", "token_type": "Bearer", "expires_in": lifetime})
        if not url.path.startswith("/compute/v1/"):
            return self.said(404, {})
        known["bearers"].append(self.headers["Authorization"].removeprefix("Bearer "))
        query = dict(urllib.parse.parse_qsl(url.query))
        status, answer = state.answer(self.command, url.path.removeprefix("/compute/v1"), json.loads(text) if text else None, query)
        if self.command == "DELETE" and known["hold"]:
            answer = {**answer, "status": "RUNNING"}
        if "/operations/delete-" in url.path and known["hold"]:
            answer = {**answer, "status": "RUNNING"}
        self.said(status, answer)
    do_GET = do_POST = do_DELETE = any

http.server.ThreadingHTTPServer((address, port), Handler).serve_forever()
'''.replace("% SSH", f"% {SSH}")


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        h.address = h.sh("hostname -I").split()[0]
        lay_out(h)
        settings = SETTINGS
        h.sh(f"cat >{shlex.quote(h.checkout)}/Dockerfile", user=NAME, input=AGENTS)
        h.committed("an agent's image with an ssh client and the plugins")
        h.sh("mkdir -p /root/vm && cat >/root/vm/Dockerfile && docker build --quiet --tag claude-sandbox-test-vm /root/vm", input=VM, timeout=600)
        h.sh("cat >/root/google.py", input=GOOGLE)
        h.sh(f"systemd-run --quiet --unit cs-test-google python3 -I /root/google.py {shlex.quote(h.checkout)} {h.address} {HERE}")
        assert h.until(lambda: h.run(f"curl -sf http://{h.address}:{HERE}/state").status == 0, 30), h.run("journalctl --no-pager -u cs-test-google").said
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        files = {"vms": {"type": "service_account", "project_id": "p", "private_key_id": "1", "private_key": key, "client_email": ACCOUNT, "client_id": "1", "token_uri": f"http://{h.address}:{HERE}/token"},
                 "lapsed": {"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "of-an-ended-login"}}
        for name, content in files.items():
            h.sh(f"umask 077 && mkdir -p {settings}/auth-files/{name} && cat >{settings}/auth-files/{name}/credential", user=NAME, input=json.dumps(content))
        h.sh(f"umask 077 && cat >{settings}/auth.json", user=NAME, input=json.dumps({"tok": {"type": "claude-token", "token": TOKEN}, **{n: {"type": "gcp-service-account", "serviceAccount": ACCOUNT} for n in ENTRIES}}))
        for name in ENTRIES:
            h.sh(f"cat >{settings}/groups/{name}.json", user=NAME, input=json.dumps({"agentProfile": "main", "plugins": {"gcp-vm": {"auth": name, "region": "europe-west4"}}}))
            project(h, name, {"gcp-vm": {"enabled": True}}, group=name)
        h.sh(f"jq '.groups += {json.dumps(list(ENTRIES))}' {settings}/settings.json >/tmp/settings.new && cat /tmp/settings.new >{settings}/settings.json", user=NAME)
        h.installed = h.install()
        h.runs = Runs(h)
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up; after the test no session of its is left."""
    up = Up(host)
    yield up
    if up.looked and host.installed.status == 0:
        answering(host)
        host.runs.end()
        host.run("docker rm --force of-google")


def minted_for(account: str) -> str:
    return "ya29.for-" + hashlib.sha256(account.encode()).hexdigest()[:24]


def google(host) -> dict:
    """What Google was asked and has: {"subjects", "bearers", "refused", "calls", "instances"}."""
    return json.loads(host.sh(f"curl -sf http://{host.address}:{HERE}/state"))


def started(host, name: str = "vms", run=None, resume: bool = False):
    where = {"GCP_VM_API": f"http://{host.address}:{HERE}/compute/v1", "GCP_VM_SSH_PORT": str(SSH), "HTTPS_PROXY": f"http://{host.address}:{HERE}", "NO_PROXY": host.address}
    return host.runs.start(run, project=name, resume=resume, env=where)


def broker(host, s) -> str:
    """The name of the container of the session's broker."""
    found = [n for n in names(host) if n.startswith(f"claude-sandbox-plugin-{s.id}-gcp-vm-")]
    assert len(found) == 1, f"VM-58, SBX-38: the run has not one broker in a container of its own: there are {names(host)}"
    return found[0]


def agent(host, s, command: str, input: str | None = None):
    """A shell command in the agent's container, whose agent stage of gcp-vm has run."""
    lib = "/usr/local/lib/sandbox"
    stage = f'umask 022; export SANDBOX_LIB={lib} AGENT_PROMPT_FILE=/tmp/prompt PLUGIN_DIR=/opt/plugins/gcp-vm; . {lib}/interfaces/plugin/container/plugins.sh; . {lib}/interfaces/agent/container/agents.sh; [ -e ~/.ssh/gcp-vm.conf ] || . /opt/plugins/gcp-vm/agent-init.sh >/dev/null'
    return host.run(shlex.join(["docker", "exec", *(["-i"] if input is not None else []), s.agent, "sh", "-c", f"{stage}\n{command}"]), input=input, timeout=400)


def entries(host, s) -> list[str]:
    """The files of gcp-vm's entries of the run in the plugin data service's directory."""
    return host.sh(f"grep -rlaE 'PRIVATE KEY|{s.run}' {kept(STATE)}/plugin-data 2>/dev/null | grep -a gcp-vm; true").split()


def left(host, s) -> list[str]:
    return [*ended(host, s), *(n for n in names(host) if n.startswith(f"claude-sandbox-plugin-{s.id}-"))]


def test_VM_58_SEC_82_VM_101_SBX_39_the_broker_has_a_container_of_its_own_and_the_agent_its_address_and_secret_alone(stack):
    """VM-58, SEC-82, VM-101, SBX-39: a run has one broker, in a container of its own from the image `claude-sandbox-runs`, on the agent's network as `gcp-vm`; no port of it is published and it has nothing of the host mounted but its secret, nor does the host listen for it, on a port or a socket. The agent's container has of it the secret alone, which is in no environment and no definition,
    and neither the plugin's token, nor the credential, nor the service account's name."""
    s = started(stack).up()
    name = broker(stack, s)
    c, a = container(stack, name), container(stack, s.agent)
    assert c["Image"] == images(stack)[RUNS_IMAGE] and c["State"]["Running"], f"SBX-38: {c['Image']}"
    assert not c["HostConfig"]["PortBindings"] and not any(c["NetworkSettings"]["Ports"].values()), f"SEC-82: it publishes {c['NetworkSettings']['Ports']}"
    assert [m["Destination"] for m in c["Mounts"] if m["Type"] != "tmpfs" and not stack_host.of_itself(m["Destination"])] == ["/run/claude-sandbox"], f"SEC-82: it has mounted {c['Mounts']}"
    listening = stack.sh("ss --no-header --listening --tcp --unix --processes")
    assert "gcp-vm" not in listening and "vm.sock" not in listening and not stack.sh(f"find {HOME_STATE} {kept(STATE)} -name '*.sock' -path '*vm*' 2>/dev/null; true"), f"SEC-82: the host listens for it: {listening}"
    shared = set(c["NetworkSettings"]["Networks"]) & set(a["NetworkSettings"]["Networks"])
    assert [members(stack, n) for n in shared] == [{s.agent, name, "claude-sandbox-credproxy-1"}], f"SBX-39, NET-02: {[members(stack, n) for n in shared]}"
    held, secret = secret_of(stack, s.agent), secret_of(stack, name)["secret"].strip()
    assert set(held) == {"token", "plugin-gcp-vm"} and held["plugin-gcp-vm"].strip() == secret and re.fullmatch("[0-9a-f]{64}", secret), f"SBX-39: the agent's container is handed {sorted(held)}"
    has = everywhere(stack, s.agent)
    assert {t.partition("@")[0] for t in token_of(has)} == {"container"} and ACCOUNT not in has and "external_account" not in has and "PRIVATE KEY" not in has, f"VM-101: {token_of(has)}"
    assert not [m for m in a["Mounts"] if "gcp-vm" in m["Destination"] or m["Destination"].endswith(".sock")], f"VM-101: {a['Mounts']}"
    env = agent(stack, s, "env")
    assert env.status == 0, f"the check itself: gcp-vm's agent stage: {env.said}"
    assert secret not in json.dumps([a, c]) and secret not in env.said, "VM-101: the secret is in a definition, or in the agent's environment"


def test_VM_76_VM_55_VM_61_SEC_71_the_agent_brings_its_vm_up_and_ssh_vm_reaches_it_through_the_broker(stack):
    """VM-61, VM-76, VM-55, SEC-71, VM-59: from the agent's container `gcp up` brings the VM up, once the broker's own login, by ssh over the run's way out, was taken; `ssh gcp` logs in as `agent`, with sudo, and what goes through it comes back whole; the agent's container itself reaches neither the VM nor Google. The broker's Google token was minted by Google's library with the
    entry's credentialFile, of the run's plan: a key of the service account itself, as which nobody has to act."""
    s = started(stack).up()
    name = broker(stack, s)
    up = agent(stack, s, "gcp up")
    assert up.status == 0 and f"sandbox-vm-{s.run}" in up.said, f"VM-61: {up.said}\n{stack.run(f'docker logs --tail 30 {name}').said}"
    said = agent(stack, s, "ssh gcp 'id -un; sudo -n id -un; hostname'")
    assert said.status == 0 and said.said.split()[:2] == ["agent", "root"] and said.said.split()[2] == stack.sh("docker exec of-google hostname").strip(), f"VM-76, VM-55: {said.said}"
    whole = agent(stack, s, "head -c 3000000 /dev/urandom >/tmp/much; ssh gcp cat </tmp/much | cmp - /tmp/much && echo the same")
    assert whole.status == 0 and "the same" in whole.said, f"VM-76: {whole.said}"
    found = google(stack)
    assert set(found["subjects"]) == {ACCOUNT} and set(found["bearers"]) == {minted_for(ACCOUNT)} and not found["refused"], f"VM-59: {found['subjects']}, {found['bearers'][:3]}"
    assert "sandbox-vm" not in agent(stack, s, "gcp down").said and not google(stack)["instances"], "VM-64: gcp down"


def test_VM_81_VM_58_SEC_73_a_run_that_is_stopped_has_its_vm_deleted_and_nothing_of_the_broker_is_left(stack):
    """VM-81, SEC-73, SBX-14, VM-58, SBX-26: a run with its VM up is stopped: the broker sends the VM's deletion and ends, with status 0, though Compute Engine says to the last that it still deletes it; the run's entries, its keys and its log, are gone, and so are its containers and networks. Resumed, it has one broker, a new one, and no VM."""
    s = started(stack).up()
    assert agent(stack, s, "gcp up").status == 0
    name = broker(stack, s)
    assert entries(stack, s), "the check itself: the run's entries are not found while it is up"
    since = stack.sh("date +%s.%N").strip()
    stack.sh(f"curl -sf http://{stack.address}:{HERE}/hold")
    s.stop()
    s.over(120)
    assert stack.until(lambda: not left(stack, s), 90), f"SBX-33, SBX-38: there is left {left(stack, s)}"
    assert not google(stack)["instances"] and ["DELETE", f"/projects/p/zones/europe-west4-a/instances/sandbox-vm-{s.run}"] in google(stack)["calls"], "VM-81: no deletion was sent"
    died = stack.sh(f"docker events --since {since} --until \"$(date +%s.%N)\" --filter container={name} --filter event=die --format '{{{{.Actor.Attributes.exitCode}}}}'").split()
    assert died == ["0"], f"VM-81: the broker ended with {died}: it was killed, or failed"
    assert not entries(stack, s), f"SEC-73: left of the run's entries: {entries(stack, s)}"
    again = started(stack, run=s.run, resume=True).up()
    assert broker(stack, again) != name and '"vm": null' in agent(stack, again, "gcp status").said, "VM-58: the resumed run's broker"


def test_VM_122_LOG_25_a_broker_that_is_gone_is_named_by_its_address_and_the_run_goes_on(stack):
    """VM-122, LOG-25, SBX-38: the broker's container is killed: `gcp` exits 1 and names the address, `gcp-vm:<port>`, though the name leads nowhere by then; the run's user is warned and the run goes on; no other broker is started."""
    s = started(stack).up()
    name = broker(stack, s)
    stack.docker("kill", name)
    said = agent(stack, s, "gcp status")
    assert said.status == 1 and re.search(r"\bgcp-vm:\d+\b", said.said) and "Traceback" not in said.said, f"VM-122: exit status {said.status}: {said.said}"
    assert stack.until(lambda: "broker" in s.said() and "137" in s.said(), 60), f"LOG-25, LOG-05: the user is not told that the broker exited: {s.said()[-2500:]}"
    assert s.get()["exit"] is None and not [n for n in names(stack) if n.startswith(f"claude-sandbox-plugin-{s.id}-") and container(stack, n)["State"]["Running"]]


def test_VM_116_VM_117_VM_59_a_broker_that_gets_no_token_stops_the_run_which_says_why_and_leaves_nothing(stack):
    """VM-117, VM-116, VM-59: an authentication whose uploaded login Google does not take any more: the broker asks Google for a token with it, which only Google itself could answer and the run's proxy refuses: the broker exits during its start: the run stops, and its error message holds the broker's log, which names the cause; no agent's container
    was started, and nothing of the run is left."""
    since = stack.sh("date +%s.%N").strip()
    s = started(stack, "lapsed")
    assert s.over(180)["exit"] not in (0, None)
    said = s.said()
    found = google(stack)
    assert any(where.startswith("oauth2.googleapis.com") for where in found["refused"]), f"VM-59: the uploaded login was not used: {found['refused']}"
    made = stack.sh(f"docker events --since {since} --until \"$(date +%s.%N)\" --filter event=create --format '{{{{.Actor.Attributes.name}}}}'").split()
    assert [n for n in made if n.startswith(f"claude-sandbox-plugin-{s.id}-gcp-vm-")], f"VM-58, SBX-38: the broker had no container of its own: Docker made {made}"
    assert "broker" in said and "exited" in said and "oauth2.googleapis.com" in said, f"VM-117, VM-116: {said[-2500:]}"
    assert "the agent runs" not in said and stack.until(lambda: not left(stack, s), 90), f"SBX-33, SBX-38: there is left {left(stack, s)}"
    assert not entries(stack, s), "SEC-73: entries of the run are left"


def test_USR_14_an_authentication_with_neither_a_credential_nor_a_registration_starts_no_container(stack):
    """USR-14: an authentication without a credentialFile, and no provider registered (AUTH-38): the run is refused at its start with a message that names the authentication and the two ways to set it right, the registration with Google and a credential file, both in General; Docker made no container for it. A login of gcloud's in NAME's home is looked at by nobody."""
    stack.sh("umask 077 && mkdir -p ~/.config/gcloud && echo '{\"type\": \"authorized_user\", \"client_id\": \"c\", \"client_secret\": \"s\", \"refresh_token\": \"r\"}' >~/.config/gcloud/application_default_credentials.json", user=NAME)
    since = stack.sh("date +%s.%N").strip()
    said = stack.h.runs.asked(project="bare")
    if "ok" in said:
        s = Session(stack.h.runs, said["ok"])
        stack.h.runs.started.append(s)
    error = said.get("error", "")
    assert "bare" in error and "General" in error and re.search(r"\bregister", error, re.I) and re.search(r"credential file|credentialFile", error), f"USR-14: {said}"
    made = stack.sh(f"docker events --since {since} --until \"$(date +%s.%N)\" --filter event=create --format '{{{{.Actor.Attributes.name}}}}'").split()
    assert not made, f"USR-14: Docker made {made}"
