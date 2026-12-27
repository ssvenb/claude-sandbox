"""What install.sh hands root's program about the stack (REQUIREMENTS.md › Services › The services' containers: STK-28; › The user's own files: USR-20, USR-22, USR-25; › Installation and running: INST-61, INST-88, INST-89, INST-140), over a host of stand-ins (installers.py) whose stack is stack_stub.py's: the
options of `stack.up` (ARCHITECTURE.md, The stack's options), and what install.sh says and refuses of them. What root's program makes of them, on a real Docker: test_stack_beside.py."""
import json
import os
import re
import socket
import stat
from pathlib import Path

import pytest

from acceptance.installers import tree

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
CHANGES = ("image.build", "image.remove", "stack.up", "stack.restart")
CERTIFICATES = "/usr/local/share/ca-certificates"  # the ca-certs plugin's default, a directory of this machine's


def ok(done):
    assert done.returncode == 0, f"exit status {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    return done


def handed(user) -> dict:
    """The options of the one `stack.up` of the last install.sh."""
    asked = [a["args"] for a in user.stack.asked if a["op"] == "stack.up"]
    assert len(asked) == 1, f"STK-28: `stack.up` was asked for {len(asked)} times"
    return asked[0]


def mounts(user) -> dict:
    """{path: (source, write)} of the mounts it handed over, less the one of this machine's own certificates."""
    found = handed(user).get("mounts")
    assert isinstance(found, list) and all(set(m) == {"path", "source", "write"} for m in found), f"STK-28, ARCHITECTURE.md, The stack's options: mounts are {found}"
    assert len({m["path"] for m in found}) == len(found), f"USR-20: one path twice: {found}"
    return {m["path"]: (m["source"], m["write"]) for m in found if m["path"] != CERTIFICATES}


def refused(user, *named, args=(), **env) -> str:
    """install.sh, run so, stops with exit status 1 and a message naming all of `named`, having asked for no change of the stack."""
    done = user.go(*args, **env)
    assert done.returncode == 1, f"exit status {done.returncode}, not 1\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    _, mark, said = done.stderr.rpartition("❌ install.sh: ")
    assert mark and all(n in said for n in named), f"no message naming {named}:\n{done.stderr[-2500:]}"
    assert not [op for op in user.stack.ops() if op in ("stack.up", "stack.restart")], f"it changed the stack first: {user.stack.ops()}"
    return said


def configured(user, file: str, content) -> Path:
    path = user.home / ".config/claude-sandbox" / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    path.chmod(0o600)
    return path


# --- INST-88, INST-89, INST-61, INST-140: the environment file --------------------------------------------------------------------------------------------------

def test_INST_88_STK_28_the_environment_file_is_handed_over_with_each_variable_named(user):
    """INST-88: `SANDBOX_HOST_NAME` with the host's name, `SANDBOX_SETTINGS_DIR` and `CLAUDE_SANDBOX_LOG=debug` as install.sh's environment sets them, and each variable `--env` names (repeatable), as it has it; one line each, each character as it is; no other variable of its, PATH and the services' addresses among
    them. The drivers still on the host find the same in the home (ARCHITECTURE.md, The steps of stage 5), for the user alone."""
    settings = user.tmp / "settings here"
    settings.mkdir(mode=0o700)
    odd = "a b=c $HOME 'q' \"d\" %h \\e # \x0c\u2028\x85\x1c."  # the last four end a line for Python's splitlines() alone
    ok(user.go("--env", "GITHUB_API_URL", "--env=ODD", SANDBOX_SETTINGS_DIR=str(settings), CLAUDE_SANDBOX_LOG="debug", GITHUB_API_URL="https://ghe.example/api", ODD=odd, NOT_NAMED="x", SANDBOX_DELEGATION_DIR="/not/this"))
    text = handed(user)["environment"]
    assert text.endswith("\n") and sorted(text.removesuffix("\n").split("\n")) == sorted([f"SANDBOX_HOST_NAME={socket.gethostname()}", f"SANDBOX_SETTINGS_DIR={settings}", "CLAUDE_SANDBOX_LOG=debug", "GITHUB_API_URL=https://ghe.example/api", f"ODD={odd}"]), f"INST-88: {text!r}"
    file = user.home / ".config/claude-sandbox/environment"
    assert file.read_text() == text and stat.S_IMODE(file.stat().st_mode) in (0o600, 0o400) and not file.is_symlink()


def test_INST_88_INST_89_what_is_not_set_is_not_there_and_nothing_of_before_is_kept(user):
    """INST-88, INST-89: with none of them set the file is the host's name alone, whatever the file and the options of before had; a log level that is not `debug` is none (LOG-12)."""
    ok(user.go("--env", "ODD", ODD="1", CLAUDE_SANDBOX_LOG="debug"))
    ok(user.go(CLAUDE_SANDBOX_LOG="info"))
    assert handed(user)["environment"] == f"SANDBOX_HOST_NAME={socket.gethostname()}\n", f"INST-89: {handed(user)['environment']!r}"
    assert (user.home / ".config/claude-sandbox/environment").read_text() == handed(user)["environment"]


def test_INST_61_a_variable_that_is_not_set_stops_it_before_anything_changes(user):
    """INST-61: `--env NAME` of a variable install.sh's own environment does not set: exit status 1, naming it; nothing changed. One that is set and empty is one."""
    before = tree(user.home) if user.home.exists() else {}
    refused(user, "NOT_THERE", args=("--env", "SET", "--env", "NOT_THERE"), SET="1")
    assert (tree(user.home) if user.home.exists() else {}) == before and not [op for op in user.stack.ops() if op in CHANGES], "INST-61: it changed something first"
    ok(user.go("--env", "EMPTY", EMPTY=""))
    assert "EMPTY=" in handed(user)["environment"].splitlines()


@pytest.mark.parametrize("name", ["SANDBOX_SETTINGS_DIR", "ONE_OF_MINE"])
@pytest.mark.parametrize("sneaked", ["/odd\nPATH=/evil", "/odd\rPATH=/evil"], ids=["a newline", "a carriage return"])
def test_INST_140_a_line_break_in_a_value_stops_it_naming_the_variable(user, name, sneaked):
    """INST-140: the settings directory, or a variable that `--env` names, has a line break: exit status 1, naming it; the environment file is as it was."""
    file = configured(user, "environment", "SANDBOX_HOST_NAME=of-before\n")
    refused(user, name, args=("--env", name) if name == "ONE_OF_MINE" else (), **{name: sneaked})
    assert file.read_text() == "SANDBOX_HOST_NAME=of-before\n", "INST-140: the environment file is another"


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


# --- USR-20: what the user's executor has mounted ----------------------------------------------------------------------------------------------------------------------------

def said_of(done, path) -> str:
    """The one line in which install.sh says that the executor has `path` mounted."""
    lines = [ln for ln in done.stdout.splitlines() if re.search(rf"(?<![\w./-]){re.escape(str(path))}(?![\w/-]|\.\w)", ln) and re.search(r"\b(writ|read)", ln)]
    assert len(lines) == 1, f"USR-20: not one line that says whether {path} is written: {lines}\n{done.stdout[-3000:]}"
    return lines[0]


def test_USR_20_the_settings_and_the_logins_directory_are_written_and_made_where_missing(user):
    """USR-20: on a home without any of them: the settings directory and claude's config directory, both made, 0700 and the user's, to read and write; of what is only read (copilot's directory, ~/.claude.json, gcloud's directory) nothing, since it is not there; never the home itself. One line says of each that it is written."""
    done = ok(user.go())
    settings, claude = user.home / ".config/claude-sandbox", user.home / ".claude"
    assert mounts(user) == {str(settings): (str(settings), True), str(claude): (str(claude), True)}, f"USR-20: {mounts(user)}"
    for folder in (settings, claude):
        assert folder.is_dir() and stat.S_IMODE(folder.stat().st_mode) == 0o700, f"USR-20: {folder}: {oct(folder.stat().st_mode)}"
        assert "writ" in said_of(done, folder)


def test_USR_20_what_is_only_read_is_mounted_where_it_is_there(user):
    """USR-20, USR-22, USR-11: copilot's config directory, gcloud's (the directory of the application default credentials, whether or not the file is there) and ~/.claude.json, a file directly in the home and so by itself, each there: to read alone, at its path; a line for each."""
    for folder in (".copilot", ".config/gcloud"):
        (user.home / folder).mkdir(parents=True)
    (user.home / ".claude.json").write_text("{}")
    done = ok(user.go())
    found = mounts(user)
    for path in (".copilot", ".config/gcloud", ".claude.json"):
        assert found.pop(str(user.home / path), None) == (str(user.home / path), False), f"USR-20: {path}: {mounts(user)}"
        assert "read" in said_of(done, user.home / path)
    assert set(found) == {str(user.home / ".config/claude-sandbox"), str(user.home / ".claude")}, f"USR-20: more than that: {found}"
    if os.path.isdir(CERTIFICATES):
        assert [m for m in handed(user)["mounts"] if m["path"] == CERTIFICATES] == [{"path": CERTIFICATES, "source": os.path.realpath(CERTIFICATES), "write": False}], "USR-20: the ca-certs plugin's directory"


def test_USR_20_the_directories_that_the_settings_name_are_mounted_in_the_defaults_place(user):
    """USR-20: this machine's settings name other config directories for claude and copilot and another one for ca-certs: these are mounted, claude's to write and made where it is missing, and of the defaults none."""
    there = user.tmp / "elsewhere"
    for name in ("copilot", "certificates"):
        (there / name).mkdir(parents=True)
    for name in (".claude", ".copilot"):
        (user.home / name).mkdir(parents=True)
    configured(user, "settings.json", {"agents": {"claude": {"homeDir": str(there / "claude")}, "copilot": {"homeDir": str(there / "copilot")}}, "plugins": {"ca-certs": {"dir": str(there / "certificates")}}})
    ok(user.go())
    found = mounts(user)
    assert found == {str(user.home / ".config/claude-sandbox"): (str(user.home / ".config/claude-sandbox"), True), str(there / "claude"): (str(there / "claude"), True), str(there / "copilot"): (str(there / "copilot"), False),
                     str(there / "certificates"): (str(there / "certificates"), False)}, f"USR-20: {found}"
    assert CERTIFICATES not in [m["path"] for m in handed(user)["mounts"]] and stat.S_IMODE((there / "claude").stat().st_mode) == 0o700


def test_USR_20_another_settings_directory_is_mounted_and_read(user):
    """USR-20, INST-88: `SANDBOX_SETTINGS_DIR` names another settings directory: that one is mounted to write, made where it is missing, the default one not; and what is mounted besides goes by its settings."""
    settings, claude = user.tmp / "mine", user.tmp / "claude-of-mine"
    ok(user.go(SANDBOX_SETTINGS_DIR=str(settings)))
    assert mounts(user)[str(settings)] == (str(settings), True) and str(user.home / ".config/claude-sandbox") not in mounts(user) and settings.is_dir()
    (settings / "settings.json").write_text(json.dumps({"agents": {"claude": {"homeDir": str(claude)}}}))
    ok(user.go(SANDBOX_SETTINGS_DIR=str(settings)))
    assert set(mounts(user)) == {str(settings), str(claude)}, f"USR-20: {mounts(user)}"


def test_USR_20_the_directories_of_googles_credentials_and_of_what_a_federated_one_names(user):
    """USR-20, USR-11, USR-12: `--env GOOGLE_APPLICATION_CREDENTIALS` names the application default credentials elsewhere: that file's directory; a federated credential of an authentication names its subject token's file in a third directory: that one; both to read alone, and never a file alone."""
    adc, tokens = user.tmp / "adc", user.tmp / "tokens"
    adc.mkdir(), tokens.mkdir()
    (adc / "my.json").write_text("{}")
    (tokens / "subject").write_text("t")
    configured(user, "auth.json", {"cloud": {"type": "gcp-service-account"}})
    configured(user, "auth-files/cloud/credential", {"type": "external_account", "audience": "//iam.googleapis.com/x", "token_url": "https://sts.googleapis.com/v1/token", "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
                                                     "credential_source": {"file": str(tokens / "subject")}})
    ok(user.go("--env", "GOOGLE_APPLICATION_CREDENTIALS", GOOGLE_APPLICATION_CREDENTIALS=str(adc / "my.json")))
    found = mounts(user)
    assert found.get(str(adc)) == (str(adc), False) and found.get(str(tokens)) == (str(tokens), False), f"USR-20: {found}"


def test_USR_20_a_link_on_the_way_is_resolved_for_the_source_and_the_path_stays_as_written(user):
    """USR-20 (ARCHITECTURE.md, What the user's executor has mounted): ~/.claude is a link into a dotfiles repository: mounted at ~/.claude, its source where the link leads."""
    real = user.home / "dotfiles/claude"
    real.mkdir(parents=True)
    (user.home / ".claude").symlink_to("dotfiles/claude")
    ok(user.go())
    assert mounts(user)[str(user.home / ".claude")] == (os.path.realpath(real), True), f"USR-20: {mounts(user)}"
    assert (user.home / ".claude").is_symlink()


def test_USR_20_mount_adds_directories_to_read(user):
    """USR-20: `--mount DIR`, twice: each to read alone, with a line; not kept by the next run that does not name it."""
    first, second = user.tmp / "a project's files", user.tmp / "second"
    first.mkdir(), second.mkdir()
    done = ok(user.go("--mount", str(first), f"--mount={second}"))
    assert {k: v for k, v in mounts(user).items() if k in (str(first), str(second))} == {str(first): (str(first), False), str(second): (str(second), False)}, f"USR-20: {mounts(user)}"
    assert "read" in said_of(done, first) and "read" in said_of(done, second)
    ok(user.go())
    assert not {str(first), str(second)} & set(mounts(user)), "STK-28: the options are those of the last run alone"


UNFIT = {"the home itself": lambda u: u.home, "a directory above the home": lambda u: u.home.parent, "one that is not there": lambda u: u.tmp / "nowhere", "one of the host image's own": lambda u: Path("/etc")}


@pytest.mark.parametrize("which", UNFIT)
def test_USR_20_a_mount_that_cannot_be_stops_it_naming_the_directory(user, which):
    """USR-20, SEC-109, SEC-122: `--mount` names the home, a directory above it, one that is not there, or one at whose path the image has its own: exit status 1, naming it, before the stack is changed. One of another user's: test_stack_beside.py, where there is one."""
    user.home.mkdir(exist_ok=True)
    refused(user, str(UNFIT[which](user)), args=("--mount", str(UNFIT[which](user))))


def test_USR_20_a_directory_of_the_settings_that_cannot_be_mounted_is_left_out_with_a_warning(user):
    """USR-20: the settings have copilot's config directory at the home itself: it is left out, a warning names it and says why; the rest is mounted, exit status 0."""
    user.home.mkdir(exist_ok=True)
    configured(user, "settings.json", {"agents": {"copilot": {"homeDir": str(user.home)}}})
    done = ok(user.go())
    assert set(mounts(user)) == {str(user.home / ".config/claude-sandbox"), str(user.home / ".claude")}, f"USR-20: {mounts(user)}"
    warned = [ln for ln in done.stderr.splitlines() if "⚠️" in ln and re.search(rf"{re.escape(str(user.home))}(?![/\w])", ln)]
    assert warned and "home" in warned[0].replace(str(user.home), ""), f"USR-20: no warning that says why {user.home} is left out:\n{done.stderr[-2000:]}"


def test_USR_20_what_lies_in_a_directory_that_is_left_out_is_mounted_all_the_same(user):
    """USR-20, USR-22, USR-11: the settings have copilot's config directory at the home itself, which is left out with a warning that names it; ~/.claude.json and gcloud's directory, which lie in it, are mounted, to read alone, with a line for each, and no warning names them."""
    (user.home / ".config/gcloud").mkdir(parents=True)
    (user.home / ".claude.json").write_text("{}")
    configured(user, "settings.json", {"agents": {"copilot": {"homeDir": str(user.home)}}})
    done = ok(user.go())
    inner = [user.home / ".claude.json", user.home / ".config/gcloud"]
    assert mounts(user) == {**{str(user.home / d): (str(user.home / d), True) for d in (".config/claude-sandbox", ".claude")}, **{str(p): (str(p), False) for p in inner}}, f"USR-20: {mounts(user)}"
    for path in inner:
        assert "read" in said_of(done, path)
    assert warned(done, user.home) and not [p for p in inner if warned(done, p)], f"USR-20: {done.stderr[-2000:]}"


def test_USR_20_what_lies_in_a_directory_that_roots_program_refuses_is_mounted_all_the_same(user):
    """USR-20, SEC-122: copilot's config directory is one that root's program alone can tell is not to be, for what the image has there; ca-certs' lies in it: the first is left out with a warning that names it, the second is mounted, with its line."""
    outer, inner = user.tmp / "outer", user.tmp / "outer/certificates"
    inner.mkdir(parents=True)
    configured(user, "settings.json", {"agents": {"copilot": {"homeDir": str(outer)}}, "plugins": {"ca-certs": {"dir": str(inner)}}})
    user.stack.refuses[str(outer)] = "the host image has something of its own there"
    done = ok(user.go())
    found = {m["path"]: (m["source"], m["write"]) for m in user.stack.options["mounts"]}
    assert str(outer) not in found and found.get(str(inner)) == (str(inner), False), f"USR-20: {found}"
    assert warned(done, outer) and not warned(done, inner), f"USR-20: {done.stderr[-2000:]}"
    assert "read" in said_of(done, inner)


# --- SEC-122, USR-20, USR-22: a home that is a link --------------------------------------------------------------------------------------------------------------------------

def warned(done, path) -> list:
    """The warnings that name `path` itself, not what lies below it."""
    return [ln for ln in done.stderr.splitlines() if "⚠️" in ln and re.search(rf"(?<![\w./-]){re.escape(str(path))}(?![\w/-]|\.\w)", ln)]


@pytest.fixture
def elsewhere(user):
    """Where the user's home really is: what HOME names is a link to it, as /home/alice to /data/alice. The sandbox's state and a key of the user's are in it."""
    real = user.tmp / "data/alice"
    (real / ".local/state/claude-sandbox").mkdir(parents=True, mode=0o700)
    (real / ".local/state/claude-sandbox/service.key").write_text("k" * 64)
    (real / ".ssh").mkdir()
    (real / ".ssh/id").write_text("of-the-home")
    user.home.symlink_to(real)
    return real


def nothing_of_its_own(user, real: Path) -> None:
    """No mount that was handed over has, by where its source really is, the home, the sandbox's state or ~/.ssh in it."""
    for m in handed(user)["mounts"]:
        source = Path(os.path.realpath(m["source"]))
        for own in (real / ".ssh/id", real / ".local/state/claude-sandbox/service.key"):
            assert source != own and source not in own.parents, f"SEC-122: the user's executor is handed {own}: {m}"


REALLY = {"the home": lambda u, real: real, "above the home": lambda u, real: real.parent, "the sandbox's state": lambda u, real: real / ".local/state/claude-sandbox", "above the sandbox's state": lambda u, real: real / ".local",
          "another link to the home": lambda u, real: u.tmp / "another"}


@pytest.mark.parametrize("which", REALLY)
def test_SEC_122_USR_20_a_home_that_is_a_link_is_not_mounted_by_where_it_really_is(user, elsewhere, which):
    """SEC-122, USR-20: `--mount` names, by its real path or through another link, the home that HOME names by a link, a directory above it, the sandbox's state with the service key, or one above that: exit status 1, naming it, before the stack is changed."""
    (user.tmp / "another").symlink_to(elsewhere)
    path = str(REALLY[which](user, elsewhere))
    refused(user, path, args=("--mount", path))


@pytest.mark.parametrize("which", REALLY)
def test_SEC_122_USR_20_a_setting_that_names_a_linked_homes_real_path_is_left_out_with_a_warning(user, elsewhere, which):
    """SEC-122, USR-20: the same named by a setting (copilot's config directory): left out with a warning that names it; the settings and claude's directory are mounted, each at the path HOME gives it and from where it really is."""
    (user.tmp / "another").symlink_to(elsewhere)
    path = str(REALLY[which](user, elsewhere))
    configured(user, "settings.json", {"agents": {"copilot": {"homeDir": path}}})
    done = ok(user.go())
    assert mounts(user) == {str(user.home / d): (str(elsewhere / d), True) for d in (".config/claude-sandbox", ".claude")}, f"USR-20: {mounts(user)}"
    nothing_of_its_own(user, elsewhere)
    assert warned(done, path), f"USR-20: no warning names {path}:\n{done.stderr[-2000:]}"


@pytest.mark.parametrize("how", ["a federated credential", "the application default credentials"])
def test_USR_22_SEC_122_a_credentials_file_directly_in_the_real_home_is_mounted_alone(user, elsewhere, how):
    """USR-22, USR-12, USR-11, SEC-122: a federated credential's token, or the application default credentials, is a file directly in the home, named by where the home really is: that file alone is mounted, to read alone, and not the home."""
    file = elsewhere / "subject"
    file.write_text("{}")
    env = {}
    if how == "a federated credential":
        configured(user, "auth.json", {"cloud": {"type": "gcp-service-account"}})
        configured(user, "auth-files/cloud/credential", {"type": "external_account", "audience": "//iam.googleapis.com/x", "token_url": "https://sts.googleapis.com/v1/token", "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
                                                         "credential_source": {"file": str(file)}})
    else:
        env = {"GOOGLE_APPLICATION_CREDENTIALS": str(file)}
    ok(user.go(*(x for name in env for x in ("--env", name)), **env))
    nothing_of_its_own(user, elsewhere)
    assert str(elsewhere) not in mounts(user) and mounts(user).get(str(file)) == (str(file), False), f"USR-22: {mounts(user)}"


def test_SEC_122_a_state_that_is_a_link_is_not_mounted_by_where_it_really_is(user):
    """SEC-122: ~/.local/state is a link to another disk: `--mount` of where the sandbox's state really is, or of a directory above it: exit status 1, naming it, before the stack is changed."""
    there = user.tmp / "disk/state"
    (there / "claude-sandbox").mkdir(parents=True)
    (user.home / ".local").mkdir(parents=True)
    (user.home / ".local/state").symlink_to(there)
    for path in (there / "claude-sandbox", there.parent):
        refused(user, str(path), args=("--mount", str(path)))
