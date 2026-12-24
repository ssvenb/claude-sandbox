"""SVC-50, SVC-51: each service alone writes the files it keeps; plugins and agents write no file on
the host themselves, but the vs-code plugin's per-run data directory; `tests/unit/test_architecture.py`
fails on host code that writes in a place another owns, naming the file and the line.

Read through the check itself: a copy of this checkout (architecture.py) with stand-in host code that
writes, and `tests/unit/test_architecture.py` run on it. Two copies, made once for the module:
- WRITING: every stand-in below with its write;
- BENIGN: the same stand-ins with each write's line reading instead (same files, same line numbers).
The check passes on BENIGN, so what it fails on in WRITING is the writes; and it names each write's
file and line, as "path:line"."""
from __future__ import annotations

import re

import pytest

from acceptance import architecture as arch

# Each kind of write SVC-51 lists, as one line of a plugin's plugin.py writing at `target` (a Path in
# the user's home: a plugin's own state, the plugin data service's to keep, SVC-50).
KINDS = {
    # opening a file to write
    "open-w": 'open(target, "w").close()',
    "open-a": 'open(target, "a").close()',
    "open-x": 'open(target, "xb").close()',
    "open-r-plus": 'open(target, "r+").close()',
    "open-mode-keyword": 'open(target, mode="w").close()',
    "path-open-w": 'target.open("w").close()',
    "os-open-wronly": "os.close(os.open(target, os.O_WRONLY | os.O_CREAT, 0o600))",
    "write-text": 'target.write_text("x")',
    "write-bytes": 'target.write_bytes(b"x")',
    "copy": "shutil.copy(sys.executable, target)",
    "copyfile": "shutil.copyfile(sys.executable, target)",
    "copytree": "shutil.copytree(Path(sys.executable).parent, target)",
    "touch": "target.touch()",
    # replacing or renaming one
    "os-replace": 'os.replace(target.with_suffix(".tmp"), target)',
    "path-replace": 'target.with_suffix(".tmp").replace(target)',
    "os-rename": 'os.rename(target, target.with_suffix(".old"))',
    "path-rename": 'target.rename(target.with_suffix(".old"))',
    "move": 'shutil.move(str(target), str(target.with_suffix(".old")))',
    # removing one
    "os-remove": "os.remove(target)",
    "os-unlink": "os.unlink(target)",
    "path-unlink": "target.unlink(missing_ok=True)",
    "os-rmdir": "os.rmdir(target)",
    "path-rmdir": "target.rmdir()",
    "rmtree": "shutil.rmtree(target, ignore_errors=True)",
    # making a directory
    "os-mkdir": "os.mkdir(target)",
    "os-makedirs": "os.makedirs(target, exist_ok=True)",
    "path-mkdir": "target.mkdir(parents=True, exist_ok=True)",
    # making a link
    "os-symlink": 'os.symlink("/etc/hostname", target)',
    "path-symlink-to": 'target.symlink_to("/etc/hostname")',
    "os-link": 'os.link("/etc/hostname", target)',
    "path-hardlink-to": 'target.hardlink_to("/etc/hostname")',
    # changing a mode
    "os-chmod": "os.chmod(target, 0o600)",
    "path-chmod": "target.chmod(0o600)",
    # changing an owner
    "os-chown": "os.chown(target, os.getuid(), os.getgid())",
    "os-lchown": "os.lchown(target, os.getuid(), -1)",
    "shutil-chown": "shutil.chown(target, user=os.getuid())",
}
# A file-writing command host code starts (SVC-51: "the programs they start"), as one line of a plugin's
# plugin.py: through subprocess (an argv, a bare name or an absolute path), os.system, os.exec* or a shell.
# No argv here begins with a shell's name: that is INST-99's to refuse, and would fail the check without
# naming the write.
COMMANDS = {
    "run-mkdir": 'subprocess.run(["mkdir", "-p", str(target)], check=False)',
    "check-call-rm": 'subprocess.check_call(["rm", "-rf", str(target)])',
    "popen-ln": 'subprocess.Popen(["ln", "-s", "/etc/hostname", str(target)]).wait()',
    "call-chmod": 'subprocess.call(["chmod", "600", str(target)])',
    "run-chown": 'subprocess.run(["chown", str(os.getuid()), str(target)], check=False)',
    "check-output-mv": 'subprocess.check_output(["mv", str(target), str(target) + ".old"])',
    "run-cp": 'subprocess.run(["cp", "/etc/hostname", str(target)], check=False)',
    "run-touch": 'subprocess.run(["touch", str(target)], check=False)',
    "run-tee": 'subprocess.run(["tee", str(target)], input=b"x", capture_output=True, check=False)',
    "run-install": 'subprocess.run(["install", "-m", "600", "/etc/hostname", str(target)], check=False)',
    "run-rmdir": 'subprocess.run(["rmdir", str(target)], check=False)',
    "run-absolute-rm": 'subprocess.run(["/bin/rm", "-f", str(target)], check=False)',
    "run-usr-bin-mkdir": 'subprocess.run(("/usr/bin/mkdir", str(target)), check=False)',
    "os-system-mkdir": 'os.system(f"mkdir -p {target}")',
    "os-system-chmod": 'os.system("chmod 600 " + str(target))',
    "os-popen-touch": 'os.popen(f"touch {target}").close()',
    "shell-true-cp": 'subprocess.run(f"cp /etc/hostname {target}", shell=True, check=False)',
    "shell-true-tee": 'subprocess.run("echo x | tee " + str(target), shell=True, check=False)',
    "execvp-rm": 'os.execvp("rm", ["rm", "-f", str(target)])',
    "execv-chmod": 'os.execv("/bin/chmod", ["chmod", "600", str(target)])',
    "execlp-touch": 'os.execlp("touch", "touch", str(target))',
}
# What stands in for a write in BENIGN: a read of the same place.
READ = "target.exists()"

# A service writing in another service's directory (SVC-10), or in the user's agent login file (the
# agent service's, SVC-50); and, beside each, the same service writing one of its own working files, which it
# may (its state it keeps through the storage port: STO-14, test_storage_layers.py).
ELSEWHERE = '{op}(os.path.expanduser("~/.local/state/claude-sandbox/{place}"){args})'
SERVICES = {
    # id: (the service's module the write is appended to, the file it writes, one it may write: none of the polling
    # service's, which keeps no directory, SVC-10)
    "poll-in-agent": ("src/services/poll/host/daemon.py", "agent/stand-in", None),
    "credproxy-in-sessions": ("src/services/credproxy/host/daemon.py", "sessions/stand-in", "credproxy/runs/a/0/routes"),
    "plugin-data-in-delegation": ("src/services/plugin_data/host/daemon.py", "delegation/stand-in", "plugin-data/files/keeper/stand-in"),
    "credentials-in-credproxy": ("src/services/credentials/host/daemon.py", "credproxy/stand-in", "credentials/runs/a/credentials/stand-in"),
    "agent-in-credentials": ("src/services/agent/host/daemon.py", "credentials/stand-in", "agent/homes/claude/0a1b2c/stand-in"),
}
LOGIN_FILE = 'open(os.path.expanduser("~/.claude/.credentials.json"), "w").close()'

# The vs-code plugin's own files: what it writes in its per-run data directory is the exception.
VSCODE = "plugins/vs-code/host/vscode.py"


def build(root, writing: bool) -> dict[str, arch.Placed]:
    """The stand-ins in the copy at `root`, each with its write (`writing`) or a read in its place;
    {id: where its write is}."""
    def w(line):
        return line if writing else READ

    placed = {}
    for kind, line in KINDS.items():
        placed[f"plugin:{kind}"] = arch.plugin(root, f"svc51-{kind}", w(line))
    for kind, line in COMMANDS.items():
        placed[f"command:{kind}"] = arch.plugin(root, f"svc51-command-{kind}", w(line))
    # an agent's agent.py, an agent's and a plugin's host/ module, a program a plugin starts
    placed["agent:agent.py"] = arch.agent(root, "svc51-agent", w('target.write_text("login")'))
    placed["agent:host-module"] = arch.module(root, "agents/svc51-agent/host/login.py",
                                              w('open(target, "w").close()'))
    placed["plugin:host-module"] = arch.module(root, "plugins/svc51-host/host/cache.py", w("target.mkdir()"))
    arch.plugin(root, "svc51-host", "pass")
    placed["plugin:started-program"] = arch.module(root, "plugins/svc51-program/host/tidy",
                                                   w("os.unlink(target)"), program=True)
    arch.plugin(root, "svc51-program", "pass",
                start='subprocess.run([sys.executable, str(Path(run.dir) / "host" / "tidy")], check=False)')
    # the services: another's place written; their own (both copies) never named
    for sid, (rel, other, own) in SERVICES.items():
        placed[f"service:{sid}"] = arch.append(root, rel, "os.getcwd()" if not writing and own is None else
                                               ELSEWHERE.format(op="open", place=other if writing else own, args=', "w"'))
    placed["service:credentials-in-login-file"] = arch.append(
        root, "src/services/credentials/host/tokens.py",
        LOGIN_FILE if writing else 'os.path.exists(os.path.expanduser("~/.claude/.credentials.json"))')
    # vs-code: a write outside its per-run data directory, in its plugin.py and in host/vscode.py
    placed["vs-code:plugin.py"] = arch.append(root, "plugins/vs-code/plugin.py",
                                              'Path.home().joinpath(".cache", "vs-code-stand-in").mkdir()'
                                              if writing else 'Path.home().joinpath(".cache", "vs-code-stand-in").exists()')
    placed["vs-code:host-in-agent"] = arch.append(
        root, VSCODE, ELSEWHERE.format(op="open", place="agent/stand-in", args=', "w"') if writing
        else 'Path.home().joinpath(".cache", "vs-code-stand-in").exists()')
    return placed


@pytest.fixture(scope="module")
def benign(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("benign"))
    build(root, writing=False)
    return arch.run_check(root)


@pytest.fixture(scope="module")
def writing(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("writing"))
    return build(root, writing=True), arch.run_check(root)


def _passes(verdict: arch.Verdict) -> None:
    assert verdict.code == 0, ("the architecture check fails on the stand-ins without their writes, so its verdict "
                               "on the writes says nothing:\n" + verdict.out[-6000:])


def _named(writing, key: str) -> None:
    placed, verdict = writing
    where = placed[key]
    assert verdict.code != 0, (f"tests/unit/test_architecture.py passes, though {where.path}:{where.line} writes a "
                               f"file in a place SVC-50 gives another owner (SVC-51)")
    assert verdict.names(where.path, where.line), (
        f"tests/unit/test_architecture.py fails but does not name {where.path}:{where.line}, the write "
        f"(SVC-51):\n{verdict.out[-6000:]}")


@pytest.mark.parametrize("kind", KINDS)
def test_SVC_51_a_plugin_writing_a_file_on_the_host_fails_the_check_naming_file_and_line(kind, benign, writing):
    """SVC-50, SVC-51: a plugin's plugin.py writes no file on the host itself (its state goes through the
    plugin data service); each kind of write SVC-51 lists fails the check, naming the file and the line."""
    _passes(benign)
    _named(writing, f"plugin:{kind}")


@pytest.mark.parametrize("kind", COMMANDS)
def test_SVC_51_a_file_writing_command_host_code_starts_fails_the_check_naming_file_and_line(kind, benign, writing):
    """SVC-51: the programs host code starts are host code too; a plugin's plugin.py that starts a
    file-writing command (mkdir, rm, ln, chmod, chown, mv, cp, touch, tee, install, rmdir), through
    subprocess, os.system, os.popen, a shell or os.exec*, fails the check, naming the file and the line."""
    _passes(benign)
    _named(writing, f"command:{kind}")


@pytest.mark.parametrize("key", ["agent:agent.py", "agent:host-module"])
def test_SVC_51_an_agent_writing_a_file_on_the_host_fails_the_check_naming_file_and_line(key, benign, writing):
    """SVC-50, SVC-51 (AGS-09): an agent's agent.py and host/ modules write no file on the host (its home
    copies and the user's login file go through the agent service)."""
    _passes(benign)
    _named(writing, key)


@pytest.mark.parametrize("key", ["plugin:host-module", "plugin:started-program"])
def test_SVC_51_a_plugins_host_module_or_program_writing_a_file_fails_the_check(key, benign, writing):
    """SVC-51: a plugin's host/ modules and the programs it starts (one without a .py, too) are host code
    the check holds; a write in them fails it, naming the file and the line."""
    _passes(benign)
    _named(writing, key)


@pytest.mark.parametrize("key", [*(f"service:{s}" for s in SERVICES), "service:credentials-in-login-file"])
def test_SVC_51_a_service_writing_in_another_owners_place_fails_the_check(key, benign, writing):
    """SVC-50, SVC-51: each service alone writes its directory (SVC-10), and the agent service the user's
    agent login file; a service's module writing in another's fails the check, naming the file and the
    line. The same write of a working file of its own (BENIGN) passes it."""
    _passes(benign)
    _named(writing, key)


@pytest.mark.parametrize("key", ["vs-code:plugin.py", "vs-code:host-in-agent"])
def test_SVC_51_the_vs_code_exception_is_its_per_run_data_directory_alone(key, benign, writing):
    """SVC-50, SVC-51, DATA-10: the vs-code plugin may write its per-run data directory, nothing else; a
    write of its elsewhere fails the check, naming the file and the line."""
    _passes(benign)
    _named(writing, key)


def test_SVC_51_the_vs_code_plugins_per_run_data_directory_is_not_named(benign, writing):
    """SVC-50, DATA-10: the one named exception: the vs-code plugin's writes in its per-run data directory
    (~/.local/share/claude-sandbox/vscode/<RUN_ID>, its settings.json) pass the check, and are not
    named when the check fails on other host code; the check does fail on that other code."""
    _passes(benign)
    placed, verdict = writing
    _named(writing, "plugin:open-w")
    appended = placed["vs-code:host-in-agent"].line
    named = sorted({int(n) for n in re.findall(rf"{VSCODE}:(\d+)", verdict.out)} - {appended})
    assert not named, f"the vs-code plugin's writes in its per-run data directory named by the check: {named}"
