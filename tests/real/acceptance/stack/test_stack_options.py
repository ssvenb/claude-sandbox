"""What install.sh hands root's program about the stack (REQUIREMENTS.md › Services › The services' containers: STK-28, STK-37; › Installation and running: INST-61, INST-88, INST-89, INST-140, INST-161; USR-01, USR-25), over a host of stand-ins (installers.py) whose stack is stack_stub.py's: the
options of `stack.up` (ARCHITECTURE.md, The stack's options), and what install.sh says and refuses of them. What root's program makes of them, on a real Docker: test_stack_beside.py."""
import base64
import json
import os
import re
import socket
from pathlib import Path

import pytest

from acceptance.installers import tree

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
CHANGES = ("image.build", "image.remove", "stack.up", "stack.restart")
CERTIFICATES = Path("/usr/local/share/ca-certificates")  # a directory of this machine's: whatever it holds is what install.sh reads here
MOST = 512 << 10


def ok(done):
    assert done.returncode == 0, f"exit status {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    return done


def handed(user) -> dict:
    """The options of the one `stack.up` of the last install.sh."""
    asked = [a["args"] for a in user.stack.asked if a["op"] == "stack.up"]
    assert len(asked) == 1, f"STK-28: `stack.up` was asked for {len(asked)} times"
    return asked[0]


def refused(user, *named, args=(), **env) -> str:
    """install.sh, run so, stops with exit status 1 and a message naming all of `named`, having asked for no change of the stack."""
    done = user.go(*args, **env)
    assert done.returncode == 1, f"exit status {done.returncode}, not 1\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    _, mark, said = done.stderr.rpartition("❌ install.sh: ")
    assert mark and all(n in said for n in named), f"no message naming {named}:\n{done.stderr[-2500:]}"
    assert not [op for op in user.stack.ops() if op in ("stack.up", "stack.restart")], f"it changed the stack first: {user.stack.ops()}"
    return said


# --- INST-88, INST-89, INST-61, INST-140: the environment file --------------------------------------------------------------------------------------------------

def test_INST_88_STK_28_the_environment_file_is_handed_over_with_each_variable_named(user):
    """INST-88: `SANDBOX_HOST_NAME` with the host's name, `CLAUDE_SANDBOX_LOG=debug` as install.sh's environment sets it, and each variable `--env` names (repeatable), as it has it; one line each, each character as it is; no other variable of its, PATH, the services' addresses and `SANDBOX_SETTINGS_DIR`, which
    names a directory that nothing reads any more, among them. None is written into the home (INST-93: test_web_options.py)."""
    odd = "a b=c $HOME 'q' \"d\" %h \\e # \x0c\u2028\x85\x1c."  # the last four end a line for Python's splitlines() alone
    ok(user.go("--env", "GITHUB_API_URL", "--env=ODD", SANDBOX_SETTINGS_DIR=str(user.tmp / "settings here"), CLAUDE_SANDBOX_LOG="debug", GITHUB_API_URL="https://ghe.example/api", ODD=odd, NOT_NAMED="x", SANDBOX_DELEGATION_DIR="/not/this"))
    text = handed(user)["environment"]
    assert text.endswith("\n") and sorted(text.removesuffix("\n").split("\n")) == sorted([f"SANDBOX_HOST_NAME={socket.gethostname()}", "CLAUDE_SANDBOX_LOG=debug", "GITHUB_API_URL=https://ghe.example/api", f"ODD={odd}"]), f"INST-88: {text!r}"


def test_INST_88_INST_89_what_is_not_set_is_not_there_and_nothing_of_before_is_kept(user):
    """INST-88, INST-89: with none of them set the file is the host's name alone, whatever the options of before had; a log level that is not `debug` is none (LOG-12)."""
    ok(user.go("--env", "ODD", ODD="1", CLAUDE_SANDBOX_LOG="debug"))
    ok(user.go(CLAUDE_SANDBOX_LOG="info"))
    assert handed(user)["environment"] == f"SANDBOX_HOST_NAME={socket.gethostname()}\n", f"INST-89: {handed(user)['environment']!r}"


def test_INST_61_a_variable_that_is_not_set_stops_it_before_anything_changes(user):
    """INST-61: `--env NAME` of a variable install.sh's own environment does not set: exit status 1, naming it; nothing changed. One that is set and empty is one."""
    before = tree(user.home) if user.home.exists() else {}
    refused(user, "NOT_THERE", args=("--env", "SET", "--env", "NOT_THERE"), SET="1")
    assert (tree(user.home) if user.home.exists() else {}) == before and not [op for op in user.stack.ops() if op in CHANGES], "INST-61: it changed something first"
    ok(user.go("--env", "EMPTY", EMPTY=""))
    assert "EMPTY=" in handed(user)["environment"].splitlines()


@pytest.mark.parametrize("sneaked", ["/odd\nPATH=/evil", "/odd\rPATH=/evil"], ids=["a newline", "a carriage return"])
def test_INST_140_a_line_break_in_a_value_stops_it_naming_the_variable(user, sneaked):
    """INST-140: a variable that `--env` names has a line break: exit status 1, naming it, and nothing of it is handed over."""
    refused(user, "ONE_OF_MINE", args=("--env", "ONE_OF_MINE"), ONE_OF_MINE=sneaked)
    assert user.stack.options is None, "INST-140: the environment file is another"


# --- USR-25 ----------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, value, named", [("HTTPS_PROXY", "http://127.0.0.1:3128", "127.0.0.1"), ("http_proxy", "http://user:pw@localhost:3128/", "localhost"), ("ALL_PROXY", "socks5://[::1]:1080", "::1"), ("HTTP_PROXY", "http://proxy.localhost:80", "proxy.localhost"),
                                                ("https_proxy", "127.8.9.1:3128", "127.8.9.1")], ids=lambda v: re.sub(r"\W+", "-", v).strip("-"))
def test_USR_25_a_proxy_on_the_hosts_loopback_that_env_names_stops_it(user, name, value, named):
    """USR-25, USR-15: `--env` names a proxy that listens on the host's loopback, which no container reaches: exit status 1 with USR-15's message (the variable, the address, `host.docker.internal`), before the stack is changed; no password of it is said."""
    said = refused(user, name, named, "host.docker.internal", args=("--env", name), **{name: value})
    assert "pw" not in said.split(), said


def test_USR_25_a_proxy_that_is_not_named_or_that_a_container_reaches_stops_nothing(user):
    """USR-25: a loopback proxy of install.sh's own environment that `--env` does not name is no matter; one at an address a container reaches, or `host.docker.internal`, is handed over; and so is a variable that is no proxy's, wherever it leads."""
    ok(user.go("--env", "HTTPS_PROXY", "--env", "GITHUB_API_URL", "--env", "HTTP_PROXY", HTTPS_PROXY="http://host.docker.internal:3128", HTTP_PROXY="http://10.1.2.3:80", ALL_PROXY="http://127.0.0.1:1", GITHUB_API_URL="http://127.0.0.1:9"))
    lines = handed(user)["environment"].splitlines()
    assert "HTTPS_PROXY=http://host.docker.internal:3128" in lines and "HTTP_PROXY=http://10.1.2.3:80" in lines and not [ln for ln in lines if ln.startswith("ALL_PROXY")], lines


# --- USR-01: nothing of the home ----------------------------------------------------------------------------------------------------------------------------

IN_THE_HOME = {".config/claude-sandbox/settings.json": '{"agents": {"claude": {"homeDir": "/nowhere/claude"}}}', ".config/claude-sandbox/auth.json": '{"tok": {"type": "claude-token", "token": "of-nina-alone"}}', ".claude/.credentials.json": "of-nina-alone",
             ".claude.json": "of-nina-alone", ".copilot/config.json": "of-nina-alone", ".config/gcloud/application_default_credentials.json": "of-nina-alone"}


@pytest.mark.parametrize("home", ["a home with nothing in it", "one with settings, authentications and logins in it"])
def test_USR_01_STK_28_nothing_of_the_home_is_handed_over_made_or_spoken_of(user, home):
    """USR-01, STK-28: install.sh hands root's program no option that names a file or directory of the home, the option `mounts` of before least of all, and nothing that such a file holds; it makes and changes none there but its launchers, the settings directory and the agents' own among them, and prints no line about one."""
    if home != "a home with nothing in it":
        for name, text in IN_THE_HOME.items():
            (user.home / name).parent.mkdir(parents=True, exist_ok=True)
            (user.home / name).write_text(text)
    of_its = lambda: {p: its for p, its in (tree(user.home) if user.home.exists() else {}).items() if any(part in Path(p).relative_to(user.home).parts for part in (".config", ".claude", ".claude.json", ".copilot"))}  # noqa: E731
    before = of_its()
    done = ok(user.go())
    options = handed(user)
    assert "mounts" not in options, f"USR-01: {options['mounts']}"
    text = json.dumps(options)
    assert str(user.home) not in text and "of-nina-alone" not in text, f"USR-01: {text[:1500]}"
    assert of_its() == before, f"USR-01: made or changed in the home: {sorted(set(of_its().items()) ^ set(before.items()))[:6]}"
    named = [ln for ln in (done.stdout + done.stderr).splitlines() if re.search(r"\.claude\b(?!-)|\.copilot|gcloud|\.config/claude-sandbox", ln)]
    assert not named, f"USR-01: {named}"


@pytest.mark.parametrize("args", [("--mount", "/srv"), ("--mount=/srv",), ("--project", "/srv/a-project", "--group", "work"), ("--project", "/srv/a-project"), ("--group", "work")], ids=" ".join)
def test_INST_61_USR_01_the_flags_that_named_a_file_or_a_project_are_none_any_more(user, args):
    """INST-61, USR-01, CFG-33 (USR-20, INST-28, INST-50 are gone): `--mount`, `--project` and `--group` are no flags of install.sh's: exit status 1, naming the argument, before anything changes; `--help` names none of them."""
    before = tree(user.home) if user.home.exists() else {}
    done = user.go(*args)
    assert done.returncode == 1 and args[0].partition("=")[0] in done.stderr.splitlines()[0], f"INST-61: exit status {done.returncode}: {done.stdout[-800:]}{done.stderr[:800]}"
    assert (tree(user.home) if user.home.exists() else {}) == before and not [op for op in user.stack.ops() if op in CHANGES], "INST-61: it changed something first"
    helped = user.run(user.root_ / "install.sh", "--help")
    assert helped.returncode == 0 and not re.findall(r"(?<![\w-])--(?:mount|project|group)\b", helped.stdout), f"INST-61: --help: {helped.stdout}"


# --- STK-37: the host's certificates ----------------------------------------------------------------------------------------------------------------------------

def test_STK_37_STK_28_the_certificates_added_to_this_host_are_handed_over_with_their_names(user):
    """STK-37, STK-28: the option `certificates` has each file in /usr/local/share/ca-certificates of this machine and the directories in it, by its path below that one, and what it holds; an empty object where there is none. (With files of the test's own there, too many bytes and a file that changed: test_stack_beside.py, on a host of its own.)"""
    ok(user.go())
    found = handed(user).get("certificates")
    there = {p.relative_to(CERTIFICATES).as_posix(): base64.b64encode(p.read_bytes()).decode() for p in sorted(CERTIFICATES.rglob("*")) if p.is_file()} if CERTIFICATES.is_dir() else {}
    if sum(len(base64.b64decode(v)) for v in there.values()) > MOST:
        pytest.skip("this machine has more certificates than may be handed over")
    assert found == there, f"STK-37: {sorted(found) if isinstance(found, dict) else found}, and there are {sorted(there)}"
