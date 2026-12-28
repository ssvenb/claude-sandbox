"""run.sh's export and import of what the user has entered (REQUIREMENTS.md › Configuration: CFG-30 to CFG-33; SECURITY.md: SEC-136 to SEC-138; INST-162), as the user meets them: the arguments, the file, what is printed and what is never. The Docker broker is a stand-in
(acceptance/token_broker.py), which is asked `stack.export` and `stack.import` in the form that acceptance/entered.py pins; no service of the sandbox runs. What the two make of a real stack: tests/real/acceptance/stack/test_stack_export.py."""
import json
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

from support.harness import REPO

from acceptance.services import own_block  # noqa: F401  the fixture

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="root may write everywhere")
MIB = 1 << 20
SECRETS = ("ak-5ecret-of-key", "TUlJRXNlY3JldGJ5dGVz")
WHAT = {"settings": {"groups": ["g"]}, "roles": {"r": {"label": "Reviewer — ünïcode"}}, "groups": {"g": {"branchPrefix": "team"}}, "projects": {"p": {"group": "g", "repo": "https://github.com/o/p.git"}},
        "authentications": {"key": {"type": "a-key", "key": SECRETS[0]}, "app": {"type": "an-app", "appId": "123"}}, "authentication-files": {"app": {"privateKeyFile": SECRETS[1]}}}
LINES = ["settings", "roles", "group g", "project p", "authentication key", "authentication app", "file app/privateKeyFile"]


@pytest.fixture
def credentials_service(own_block):  # noqa: F811
    """No service runs: neither command asks one (INST-162)."""
    return None


@pytest.fixture
def runsh(sb, token_broker, credentials_service):
    """`runsh(*args, **env)`: run.sh from a script, its umask that of a careless user; `.broker` the stand-in."""
    def run(*args, **env):
        return subprocess.run([str(REPO / "run.sh"), *map(str, args)], cwd=sb.cwd, env=sb._env(env), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, umask=0)
    run.broker, run.sb = token_broker, sb
    token_broker.kept, token_broker.takes = {"result": WHAT}, {"result": LINES}
    return run


@pytest.fixture
def folder(sb):
    """A directory that is the user's alone."""
    made = sb.tmp / "kept here"
    made.mkdir(mode=0o700)
    return made


def ops(broker) -> list[str]:
    return [a["op"] for a in broker.asked]


def secretless(done) -> None:
    said = done.stdout + done.stderr
    assert not [s for s in SECRETS if s in said], f"SEC-137: a secret is in what run.sh prints: {said[-1500:]}"
    assert "Traceback" not in said, said[-1500:]


def refused(done, *named) -> str:
    assert done.returncode == 1, f"exit status {done.returncode}, not 1: {done.stdout[-1000:]}{done.stderr[-1500:]}"
    secretless(done)
    [line] = [ln for ln in done.stderr.splitlines() if ln.startswith("❌ run.sh: ")] or [""]
    lacking = [n for n in named if str(n) not in done.stderr[done.stderr.find("❌ run.sh: "):]]
    assert line and not lacking, f"no error message that names {lacking}: {done.stderr[-1500:]}"
    return done.stderr


def warned(text: str) -> bool:
    """SEC-138: the secrets, a key's care and an LLM are each spoken of."""
    return bool(re.search(r"\bsecrets?\b", text, re.I) and re.search(r"\bkey\b", text, re.I) and re.search(r"\bLLM\b", text))


# --- the export: CFG-31, SEC-137, SEC-138 -------------------------------------------------------------------------------------------------

def test_CFG_31_SEC_137_an_export_is_one_json_object_in_a_new_file_of_the_users_alone(runsh, folder):
    """CFG-31, SEC-137, INST-162: `run.sh --export FILE`: FILE is new, a regular file, mode 0600 whatever the umask, and holds the one JSON object that the broker gave, whole; FILE's path is printed, the exit status is 0; the broker was asked for the export and nothing else, and FILE is the one thing made in its directory."""
    file = folder / "all of it.json"
    done = runsh("--export", file)
    assert done.returncode == 0, f"CFG-31: exit status {done.returncode}: {done.stdout}{done.stderr}"
    its = file.lstat()
    assert stat.S_ISREG(its.st_mode) and stat.S_IMODE(its.st_mode) == 0o600 and its.st_uid == os.getuid() and its.st_nlink == 1, f"SEC-137: {stat.filemode(its.st_mode)}"
    assert json.loads(file.read_text()) == WHAT, "CFG-31: FILE holds something else than what the sandbox gave"
    assert str(file) in done.stdout, f"CFG-31: FILE's path is not printed: {done.stdout}"
    assert runsh.broker.asked == [{"v": 1, "op": "stack.export", "args": {}}], f"SEC-136: the broker was asked {runsh.broker.asked}"
    assert [p.name for p in folder.iterdir()] == [file.name], f"SEC-137: {list(folder.iterdir())}"


def test_CFG_31_a_relative_path_is_meant_from_where_run_sh_is_started(runsh):
    """CFG-31, SEC-137: FILE as a name alone: made in the directory run.sh is started in."""
    runsh.sb.cwd.chmod(0o755)
    done = runsh("--export", "all.json")
    assert done.returncode == 0 and json.loads((runsh.sb.cwd / "all.json").read_text()) == WHAT, f"{done.stdout}{done.stderr}"


def test_SEC_138_each_export_and_the_help_say_what_the_file_is(runsh, folder):
    """SEC-138: each `--export`, a second one too, says that the file holds the authentications' secrets, is to be kept like a key and is for no LLM; and so does `--help` where it names the option. An export that is refused before anything is asked need not."""
    for name in ("one.json", "two.json"):
        done = runsh("--export", folder / name)
        assert done.returncode == 0 and warned(done.stdout + done.stderr), f"SEC-138: {done.stdout}{done.stderr}"
    said = runsh("--help")
    text = said.stdout + said.stderr
    assert "--export" in text and "--import" in text and warned(text[text.index("--export"):]), f"SEC-138: --help: {text[-2500:]}"


def test_SEC_138_the_warning_is_there_before_the_file_is(runsh, folder):
    """SEC-138: run.sh says it before it writes FILE: where the broker then gives nothing, it was said, and there is no FILE."""
    runsh.broker.kept = {"error": "failed: the credentials service does not run"}
    done = runsh("--export", folder / "all.json")
    refused(done, "the credentials service does not run")
    assert warned(done.stdout + done.stderr) and not list(folder.iterdir()), f"SEC-138, SEC-137: {done.stdout}{done.stderr}"


def places(tmp: Path) -> dict:
    """What FILE may not be: (the argument, a text that the message has)."""
    there = {}

    def made(name: str, mode: int) -> Path:
        d = tmp / name
        d.mkdir()
        d.chmod(mode)
        return d
    own = made("own", 0o700)
    (own / "there.json").write_text("mine")
    (own / "empty.json").touch()
    (own / "link.json").symlink_to(own / "nowhere.json")
    (own / "folder.json").mkdir()
    there["a file that is there"] = own / "there.json"
    there["an empty file that is there"] = own / "empty.json"
    there["a link that leads nowhere"] = own / "link.json"
    there["a directory"] = own / "folder.json"
    there["in a directory its group writes to"] = made("groups", 0o770) / "all.json"
    there["in a directory everybody writes to"] = made("everybodys", 0o707) / "all.json"
    there["in a directory everybody writes to, with the sticky bit"] = made("sticky", 0o1777) / "all.json"
    there["in root's directory"] = Path("/all-of-it.json")
    there["in a directory there is not"] = tmp / "nowhere/all.json"
    there["the standard output"] = "-"
    there["a device"] = Path("/dev/null")
    there["the standard output as a device"] = Path("/dev/stdout")
    return there


PLACES = ["a file that is there", "an empty file that is there", "a link that leads nowhere", "a directory", "in a directory its group writes to", "in a directory everybody writes to", "in a directory everybody writes to, with the sticky bit", "in root's directory",
          "in a directory there is not", "the standard output", "a device", "the standard output as a device"]


def held(top: Path) -> dict:
    return {str(p): (os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None, p.lstat().st_mode) for p in sorted(top.rglob("*"))}


@pytest.mark.parametrize("which", PLACES)
def test_SEC_137_a_place_that_is_not_the_users_alone_is_refused_before_the_broker_is_asked(runsh, sb, which):
    """SEC-137: FILE is there already (a file, a link, a directory), lies in a directory that is another's or that its group or others can write to, or is `-` or a device: exit status 1, a message that names it, the broker not asked for anything, and everything as it was."""
    top = sb.tmp / "places"
    top.mkdir()
    file = places(top)[which]
    before = held(top)
    refused(runsh("--export", file), file)
    assert not ops(runsh.broker), f"SEC-137: the broker was asked {ops(runsh.broker)} first"
    assert held(top) == before and not Path("/all-of-it.json").exists(), "SEC-137: something was made or changed"


@pytest.mark.parametrize("how", ["it is refused", "it fails", "it hangs up", "it answers no object", "no broker"])
def test_SEC_137_an_export_that_fails_leaves_nothing_of_the_file(runsh, folder, how):
    """SEC-137: the broker refuses, fails, hangs up or answers what is no export, or is not there: exit status 1, a message, and no part of FILE is left, under its name or another; tried again it goes through."""
    env = {"CLAUDE_SANDBOX_STACK": str(folder.parent / "none.sock")} if how == "no broker" else {}
    if how == "it hangs up":
        runsh.broker.says = None
    runsh.broker.kept = {"it is refused": {"error": "refused: not for you", "refused": True}, "it fails": {"error": "failed: docker did not answer"}, "it answers no object": {"result": None}}.get(how, runsh.broker.kept)
    refused(runsh("--export", folder / "all.json", **env))
    assert not list(folder.iterdir()), f"SEC-137: left behind: {list(folder.iterdir())}"
    fresh = type(runsh.broker)(runsh.sb.home)
    fresh.kept = {"result": WHAT}
    try:
        assert runsh("--export", folder / "all.json", **fresh.env).returncode == 0
    finally:
        fresh.close()


def test_SEC_137_nothing_of_an_export_is_written_anywhere_else(runsh, sb, folder):
    """SEC-137, SEC-136: with debug lines asked for (LOG-12): no secret is on standard output or standard error, and beside FILE no file of the home, of the directory run.sh is started in or of its temporary directory holds one, or is new."""
    temporary = sb.tmp / "temporary"
    temporary.mkdir()
    before = {str(p) for top in (sb.home, sb.cwd, temporary) for p in top.rglob("*")}
    done = runsh("--export", folder / "all.json", CLAUDE_SANDBOX_LOG="debug", TMPDIR=str(temporary))
    assert done.returncode == 0, done.stderr
    secretless(done)
    new = [p for top in (sb.home, sb.cwd, temporary) for p in top.rglob("*") if str(p) not in before and p.is_file()]
    assert not new, f"SEC-137: made beside FILE: {new}"


# --- the import: CFG-30, CFG-32 ---------------------------------------------------------------------------------------------------------------

def written(folder: Path, what=WHAT, mode: int = 0o600) -> Path:
    file = folder / "all.json"
    file.write_text(what if isinstance(what, str) else json.dumps(what, ensure_ascii=False))
    file.chmod(mode)
    return file


def test_CFG_30_an_import_hands_the_file_to_the_broker_and_prints_a_line_for_each_thing_without_its_content(runsh, folder):
    """CFG-30, INST-162: `run.sh --import FILE`: the broker is asked for `stack.import`, once and for nothing else, with the object that FILE holds; one line is printed for each thing that was put there, in their order, without its content; exit status 0, and FILE is as it was."""
    file = written(folder)
    was = file.read_bytes()
    done = runsh("--import", file)
    assert done.returncode == 0, f"CFG-30: exit status {done.returncode}: {done.stdout}{done.stderr}"
    assert runsh.broker.asked == [{"v": 1, "op": "stack.import", "args": {"what": WHAT}}], f"CFG-30: the broker was asked {str(runsh.broker.asked)[:1500]}"
    printed = [ln for ln in done.stdout.splitlines() if ln.strip()]
    found = [[i for i, ln in enumerate(printed) if re.search(rf"(?<![\w/-]){re.escape(name)}(?![\w/-])", ln)] for name in LINES]
    assert len(printed) == len(LINES) and [i for its in found for i in its[-1:]] == list(range(len(LINES))), f"CFG-30: printed {printed}"
    secretless(done)
    assert "https://github.com/o/p.git" not in done.stdout and file.read_bytes() == was, f"CFG-30: {done.stdout}"


@pytest.mark.parametrize("mode", [0o640, 0o620, 0o610, 0o604, 0o602, 0o601], ids=oct)
def test_CFG_32_a_file_that_others_have_any_permission_on_is_not_imported(runsh, folder, mode):
    """CFG-32: FILE gives its group or other users any permission: exit status 1, naming it, and the broker is not asked to import."""
    file = written(folder, mode=mode)
    refused(runsh("--import", file), file)
    assert "stack.import" not in ops(runsh.broker), "CFG-32: handed over all the same"


NO_OBJECT = {"no json": '{"settings": {', "nothing": "", "a list": "[]", "a text": '"settings"', "two objects": '{"settings": {}}{"roles": {}}', "bytes that are no text": None}


@pytest.mark.parametrize("which", NO_OBJECT)
def test_CFG_32_a_file_that_is_not_one_json_object_is_not_imported(runsh, folder, which):
    """CFG-32: FILE is not one JSON object: exit status 1, naming FILE, and the broker is not asked to import."""
    file = written(folder, NO_OBJECT[which] or "")
    if NO_OBJECT[which] is None:
        file.write_bytes(b'{"settings": {"x": "\xff\xfe"}}')
    refused(runsh("--import", file), file)
    assert "stack.import" not in ops(runsh.broker), "CFG-32: handed over all the same"


def test_CFG_32_a_file_that_is_not_there_is_named(runsh, folder):
    """CFG-32, CFG-30: there is no FILE, or it is a directory: exit status 1, naming it; the broker is not asked to import."""
    for file in (folder / "nowhere.json", folder):
        refused(runsh("--import", file), file)
    assert "stack.import" not in ops(runsh.broker)


def of_size(folder: Path, size: int) -> Path:
    filler = {**WHAT, "roles": {f"r{n}": {"briefing": "x" * (600 << 10)} for n in range(27)}}
    file = written(folder, filler)
    text = file.read_text()
    assert len(text.encode()) < size, "the check itself"
    file.write_text(text + " " * (size - len(text.encode())))
    return file


def test_CFG_32_a_file_of_16_mib_is_handed_over_whole_and_one_byte_more_is_not(runsh, folder):
    """CFG-32, CFG-30: FILE of 16 MiB, the most there may be: handed over whole, however the broker's wire cuts it. One byte more: exit status 1, a message that names FILE and the limit, the broker not asked to import."""
    file = of_size(folder, 16 * MIB)
    done = runsh("--import", file)
    assert done.returncode == 0 and runsh.broker.asked[-1]["args"]["what"] == json.loads(file.read_text()), f"CFG-32: exit status {done.returncode}: {done.stderr[-1500:]}"
    runsh.broker.asked.clear()
    file.write_text(file.read_text() + " ")
    refused(runsh("--import", file), file, "16")
    assert "stack.import" not in ops(runsh.broker), "CFG-32: handed over all the same"


def test_CFG_32_what_the_sandbox_will_not_take_is_named_each_thing(runsh, folder):
    """CFG-32: the sandbox changes nothing and says what is at fault: run.sh prints each thing named, no secret's value among them, and no line of something put there; exit status 1."""
    faults = ["project q: .group must name one of the project groups", "authentication lost: no key saved under this name", "file cloud/credentialFile: it rests on /home/user/subject-token"]
    runsh.broker.takes = {"error": "refused: " + "; ".join(faults), "refused": True}
    done = runsh("--import", written(folder))
    refused(done, *faults)
    assert not [name for name in LINES if name in done.stdout], f"CFG-32: it says that something was put there: {done.stdout}"


# --- the arguments: CFG-33, SEC-136 ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("args", [("--export",), ("--import",), ("--export", "FILE", "FILE"), ("--import", "FILE", "--project", "p"), ("--export", "FILE", "--chat"), ("--export", "FILE", "--import", "FILE")], ids=" ".join)
def test_CFG_30_CFG_31_without_one_file_or_with_more_beside_it_nothing_is_done(runsh, folder, args):
    """CFG-30, CFG-31: `--export` and `--import` take one FILE and nothing beside it: otherwise an error, status other than 0, no file made and the broker asked for neither."""
    done = runsh(*[str(folder / "all.json") if a == "FILE" else a for a in args])
    assert done.returncode != 0 and not list(folder.iterdir()) and not {"stack.export", "stack.import"} & set(ops(runsh.broker)), f"{done.returncode}: {done.stdout}{done.stderr}"
    assert args[0] in done.stderr, f"the message does not name {args[0]}: {done.stderr}"


# The options that run.sh has: a run's, a session's, the sweep's, and the two that are here.
OPTIONS = {"--resume", "--run-id", "--project", "--group", "--role", "--branch", "--base", "--target", "--task", "--chat", "--parent", "--set", "--help", "--list", "--attach", "--stop", "--log", "--sweep-runs", "--export", "--import"}


def test_CFG_33_run_sh_has_no_option_that_shows_or_saves_a_single_setting(runsh):
    """CFG-33: `run.sh --help` names the options there are, `--export` and `--import` among them, and none beyond those that start, find and end a run and print its logs (INST-163); `--set` is for that run alone (AUTH-08)."""
    said = runsh("--help")
    named = set(re.findall(r"(?<![\w-])--[a-z][a-z-]+", said.stdout + said.stderr))
    assert {"--export", "--import"} <= named <= OPTIONS, f"CFG-33: missing {sorted({'--export', '--import'} - named)}, more: {sorted(named - OPTIONS)}"
