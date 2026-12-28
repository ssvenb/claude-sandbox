"""The stack's keys on a real Docker under a real systemd (stack_host.py), for step 5.11 of stage 5: root's program makes and keeps the service key and the callers' tokens, each container gets its own secret and no other, and nothing of them is in the user's home (REQUIREMENTS.md › Services › The services' containers: STK-08, STK-29, STK-30;
› Callers: SVC-29; › Installation and running: INST-158; SECURITY.md: SEC-99, SEC-108, SEC-123 to SEC-125, SEC-129). What run.sh does with the driver's token: test_stack_run_sh.py; what the compose file's template says of the mounts, the web UI's containers' among them: test_stack_file.py; a key that is made anew, and a boot: test_stack.py.

One host for the file, with the web UI's containers too (web_stack.py), on which both installers have run once, for a user who has neither lingering nor a systemd user session. Pinned from ARCHITECTURE.md (The stack's secrets): the directory /var/lib/claude-sandbox/<uid> and the names of the files in it."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.services import PORTS, signed
from acceptance.stack_host import HOME, KEYS, NAME, ROOTS, SOCKET, STACKS, UID, Up, answering, service_key, token
from acceptance.stack_secrets import DRIVER, EXECUTOR, KEY, in_container, named_in, of_processes, on_the_host, secrets_of
from real.acceptance.stack.web_stack import WebHost

OTTO = "otto"
SECRET = "of-the-environment-file-alone"
ENVIRONMENT = "the environment file"
# SEC-124: which container has which, by its name in the compose file.
HAS = {**dict.fromkeys(PORTS, {KEY}), **dict.fromkeys(("web", "orchestrator", "sweep"), {DRIVER, ENVIRONMENT}), "user-executor": {EXECUTOR, ENVIRONMENT}, "web-server": set(), "sign-in": set()}
FILES = {"service.key": KEY, "driver.token": DRIVER, "executor.token": EXECUTOR}


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = WebHost()
    try:
        h.sh(f"rm /var/lib/systemd/linger/{NAME}; systemctl stop user@{UID}.service")
        h.prepared = h.install_host()
        assert h.prepared.status == 0, h.prepared.said
        h.installed = h.install_web("--env", "MY_SECRET", env={"MY_SECRET": SECRET})
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    return Up(host)


def every(host) -> dict:
    return secrets_of(host, **{ENVIRONMENT: SECRET})


# --- INST-158 -------------------------------------------------------------------------------------------------------------------------------

def test_INST_158_both_installers_go_through_without_a_user_session_of_systemds_and_without_lingering(host):
    """INST-158: NAME has no lingering and no systemd user manager: install-host.sh and ./install.sh end with exit status 0, every service answers, lingering is off still, and no user manager was started; install.sh asks for neither."""
    assert host.installed.status == 0, f"INST-158: ./install.sh ends with status {host.installed.status}:\n{host.installed.said[-2500:]}"
    answering(host)
    assert host.run(f"systemctl is-active user@{UID}.service").said.strip() != "active" and not host.sh("ls /var/lib/systemd/linger").split(), "INST-158: lingering, or a user manager of NAME's, is there after it"
    assert "linger" not in host.prepared.said + host.installed.said, "INST-158: an installer speaks of lingering"


# --- STK-29, SVC-29, SEC-99: root's files ---------------------------------------------------------------------------------------------------------------------------------

def test_STK_29_SVC_29_SEC_99_root_keeps_the_key_and_the_two_tokens_outside_every_home(stack):
    """STK-29, SVC-29, SEC-99, SEC-124: in /var/lib/claude-sandbox/<uid>, which root alone can enter, lie the service key, 32 bytes, and the tokens of `driver` and of `executor`, made from it; none of them is open to anybody but its owner. The key is the one that the services have."""
    assert stack.sh(f"stat -c '%U %a' {ROOTS}").split() == ["root", "700"], f"STK-29: {stack.sh(f'ls -lan {ROOTS}')}"
    modes = {name: stack.run(f"stat -c '%F %a' {path}").said.strip() for name, path in KEYS.items()}
    assert all(re.fullmatch(r"regular file [46]00", mode) for mode in modes.values()), f"STK-29: {modes}"
    key = bytes.fromhex(stack.sh(f"od -An -v -tx1 {KEYS['service.key']}"))
    assert len(key) == 32 and key == service_key(stack), f"SVC-29: a key of {len(key)} bytes, or not the one the services have"
    said = {name: stack.sh(f"cat {KEYS[name]}").strip() for name in ("driver.token", "executor.token")}
    assert said == {"driver.token": signed(key, "driver"), "executor.token": signed(key, "executor")}, "SEC-99: the tokens are not those of the key"
    for who in (NAME, OTTO):
        assert all(stack.run(f"cat {path}", user=who).status != 0 for path in KEYS.values()), f"SEC-124: {who} reads what root keeps"


def test_STK_29_SEC_124_no_key_and_no_token_is_in_the_home_nor_anywhere_that_a_user_of_the_host_can_read(stack):
    """STK-29, SEC-124: of all files of the host none in a home holds the service key or a token, and none that does can be read by NAME or by OTTO; nor does the environment or the command line of a process of the host's have one."""
    secrets = secrets_of(stack)
    assert "result" in stack.ask("stack.token"), "STK-08: the broker gives no token"
    found = on_the_host(stack, secrets)
    assert {what for its in found.values() for what in its} == {KEY, DRIVER, EXECUTOR}, f"the check itself: root's own files were not found: {found}"
    assert not (homes := {path: its for path, its in found.items() if path.startswith(("/home/", "/root/"))}), f"STK-29: in a home there are {homes}"
    named = stack.sh(f"find {HOME} '(' -name service.key -o -name '*.token' ')' 2>/dev/null; true").split()
    assert not named, f"STK-29: in the home there are {named}"
    readable = [(who, path) for path in found for who in (NAME, OTTO) if stack.run(f"cat {shlex.quote(path)}", user=who).status == 0]
    assert not readable, f"SEC-124: {readable} can be read"
    assert not (its := of_processes(stack, secrets)), f"SEC-124: {its}"


def test_SVC_29_STK_29_the_key_and_the_tokens_stay_through_an_install_a_restart_and_roots_unit(stack):
    """SVC-29, STK-29, SEC-99: install-host.sh and ./install.sh run again, a container restarted and root's unit started anew: each file is byte for byte the one of before."""
    before = {name: stack.sh(f"sha256sum {path}") for name, path in KEYS.items()}
    assert stack.install_host().status == 0 and stack.install_web("--env", "MY_SECRET", env={"MY_SECRET": SECRET}).status == 0
    assert "result" in stack.ask("stack.restart", container="poll")
    stack.sh("systemctl restart claude-sandbox-stack.service")
    assert {name: stack.sh(f"sha256sum {path}") for name, path in KEYS.items()} == before, "SVC-29: another key or token than before"
    answering(stack)


@pytest.mark.parametrize("how", ["is gone", "is another's"])
def test_SEC_99_a_token_that_is_missing_or_wrong_is_made_from_the_key_that_is_there(stack, how):
    """SEC-99: the driver's token, and the user's executor's, is gone from root's directory, or is one of another key: with the next `stack.up` both are the tokens of the key again, the key is as it was, and the broker gives the right one."""
    key = service_key(stack)
    for name in ("driver.token", "executor.token"):
        stack.sh(f"rm {KEYS[name]}" if how == "is gone" else f"printf '%s.%064d' {name.partition('.')[0]} 0 >{KEYS[name]}")
    assert "result" in (said := stack.ask("stack.up")), f"SEC-99: {said}"
    now = {name: stack.sh(f"cat {KEYS[name]}").strip() for name in ("driver.token", "executor.token")}
    assert now == {"driver.token": signed(key, "driver"), "executor.token": signed(key, "executor")} and service_key(stack) == key, "SEC-99: a token is not the key's"
    assert stack.ask("stack.token") == {"result": signed(key, "driver")}, "SEC-125: the broker gives another token"
    answering(stack)


# --- SEC-124: who has which ------------------------------------------------------------------------------------------------------------------------------------------------------

def test_SEC_124_each_container_has_its_own_secret_and_no_other(stack):
    """SEC-124, SVC-33, SEC-116: in the files of each container of the stack are: of a service's the service key; of the drivers' and the sweep's the driver's token and the environment file; of the user's executor's its own token and the environment file; of the web server's, the web UI's entry, none of these. (The sign-in's own: test_stack_web_sign_in.py.)"""
    secrets = every(stack)
    has = {name: {what for its in in_container(stack, stack.service(name)["Id"], secrets).values() for what in its} for name in stack.ids()}
    wrong = {name: sorted(its) for name, its in has.items() if its != HAS.get(name)}
    assert not wrong, f"SEC-124: {wrong}"
    assert set(has) == set(HAS) - {"sign-in"}, f"STK-30: the stack has {sorted(has)}"


def test_SEC_124_each_secret_is_a_file_mounted_read_only_that_NAMEs_uid_alone_reads(stack):
    """SEC-124, SVC-30, SEC-100: the file that holds a secret is, in each container, one that is mounted by itself, read-only, NAME's and open to nobody else."""
    wrong, secrets = {}, every(stack)
    for name, cid in stack.ids().items():
        mounts = {m["Destination"]: m["RW"] for m in stack.service(name)["Mounts"]}
        for path in in_container(stack, cid, secrets):
            its = stack.sh(f"docker exec {cid} stat -L -c '%F %u %a' {shlex.quote(path)}").strip()
            if mounts.get(path) is not False or not re.fullmatch(rf"regular file {UID} [46]00", its):
                wrong[f"{name}: {path}"] = f"mounted to write: {mounts.get(path)}; {its}"
    assert not wrong, f"SEC-124: {wrong}"


def test_SEC_129_STK_29_no_file_or_directory_of_the_home_is_mounted_but_in_the_users_executors_container(stack):
    """SEC-129, STK-29, STK-14: by the kernel's own word on each container's mounts (where in its file system each begins), none of any container of the stack but the user's executor's begins in NAME's home, by whatever way it was mounted; of the user's executor's, neither its token nor the environment file does."""
    begins = {name: {(words := line.split())[4]: words[3] for line in stack.sh(f"docker exec {cid} cat /proc/self/mountinfo").splitlines()} for name, cid in stack.ids().items()}
    assert any(root.endswith("/service.key") for root in begins["sandbox"].values()), f"the check itself: the service key is no mount of the sandbox service: {begins['sandbox']}"
    of_home = {name: its for name, mounts in begins.items() if (its := {at: root for at, root in mounts.items() if root == HOME or root.startswith(f"{HOME}/")})}
    executors = of_home.pop("user-executor", {})
    assert not of_home, f"SEC-129: mounted from the home are {of_home}"
    assert not [at for at in executors if at.endswith((".token", "/environment"))], f"STK-29: mounted from the home are {executors}"


def test_SEC_124_no_secret_is_in_a_containers_definition_environment_or_diagnostics(stack):
    """SEC-124: neither what Docker says of a container (its environment, command and labels among it), nor the environment of its processes, nor what root's unit, the broker and the containers wrote to the journal has the key, a token or a value of the environment file."""
    secrets = every(stack)
    wrong = {name: its for name in stack.ids() if (its := named_in(json.dumps(stack.service(name)), secrets))}
    wrong |= {f"{name}'s processes": its for name, cid in stack.ids().items() if (its := named_in(stack.sh(f"docker exec {cid} sh -c 'cat /proc/[0-9]*/environ /proc/[0-9]*/cmdline 2>/dev/null; true'"), {k: v for k, v in secrets.items() if k != ENVIRONMENT}))}
    wrong |= {"the journal": its} if (its := named_in(stack.sh("journalctl --no-pager -o json --all"), secrets)) else {}
    wrong |= {"what the installers printed": its} if (its := named_in(stack.prepared.said + stack.installed.said, secrets)) else {}
    assert not wrong, f"SEC-124: {wrong}"


# --- STK-08, SEC-125: stack.token -------------------------------------------------------------------------------------------------------------------------------------------------

def test_SEC_125_STK_08_the_broker_gives_NAME_the_drivers_token_and_nothing_else(stack):
    """SEC-125, STK-08, SEC-108: `stack.token`, asked by NAME, who is in no group of Docker's, answers the driver's token; it takes nothing: with a caller's identity, a container's name or a file it is refused. `stack.status` has none of the secrets."""
    assert "docker" not in stack.sh(f"id -nG {NAME}").split(), "the check itself"
    assert stack.ask("stack.token") == {"result": token(stack, "driver")}, "SEC-125: that is not the driver's token"
    for args in ({"identity": "executor"}, {"container": "agent"}, {"file": KEYS["service.key"]}):
        said = stack.ask("stack.token", **args)
        assert said.get("refused") is True and not named_in(json.dumps(said), secrets_of(stack)), f"SEC-108: stack.token {args}: {said}"
    assert not (its := named_in(json.dumps(stack.ask("stack.status")), every(stack))), f"STK-08: stack.status says {its}"


def test_SEC_125_another_user_gets_no_token_even_where_the_socket_is_open_to_them(stack):
    """SEC-125: OTTO cannot open the socket; with it opened to everybody by root, OTTO, and root too, connect to it and get no token: the broker goes by the uid that the kernel names. NAME gets it all the while."""
    secrets, folder = secrets_of(stack), STACKS.rpartition("/")[0]
    assert stack.ask("stack.token", who=OTTO).get("unreached") is True, "SEC-123: OTTO opens the socket"
    modes = stack.sh(f"stat -c %a {folder} {STACKS}").split()
    stack.sh(f"chmod 755 {folder}; chmod 666 {STACKS}")
    try:
        assert stack.run(f"python3 -I -c \"import socket; socket.socket(socket.AF_UNIX).connect('{STACKS}')\"", user=OTTO).status == 0, "the check itself: OTTO does not reach the socket"
        for who in (OTTO, "root"):
            said = stack.ask("stack.token", who=who)
            assert "result" not in said and not named_in(json.dumps(said), secrets), f"SEC-125: {who} is given the token"
        assert "result" in stack.ask("stack.token"), "the check itself"
    finally:
        stack.sh(f"chmod {modes[0]} {folder}; chmod {modes[1]} {STACKS}")


def test_SEC_123_SEC_125_the_sandbox_service_gets_no_token_of_the_broker(stack):
    """SEC-123, SEC-125, SEC-111: on the broker's own socket `stack.token` is refused, to NAME and to a process of NAME's uid in the sandbox service's container, which has that socket; the other socket is in no container of the stack."""
    assert (said := stack.ask("stack.token", at=SOCKET)).get("refused") is True, f"SEC-123: {said}"
    ask = shlex.join(["docker", "exec", "-i", stack.service("sandbox")["Id"], "python3", "-I", "-", SOCKET, json.dumps({"v": 1, "op": "stack.token", "args": {}})])
    said = json.loads(stack.sh(ask, input=stack_host.ASK))
    assert said.get("refused") is True and not named_in(json.dumps(said), secrets_of(stack)), f"SEC-123: {said}"
    there = [name for name, cid in stack.ids().items() if name not in ("web-server", "sign-in") and stack.run(f"docker exec {cid} test -e {STACKS}").status == 0]
    assert not there, f"SEC-123: the stack's socket is in the containers of {there}"
