"""USR-01 (REQUIREMENTS.md › Services): no code of the sandbox's opens a directory or a file of the user's home, or one that a setting names; `tests/unit/test_architecture.py` fails on code
that does, naming the file and the line. What may is no part of these stand-ins: run.sh's export and import, what install.sh reads of the files its flags name and of the host's certificates, and
the migration script. That no container has any of it mounted: test_stack_file.py (STK-14).

Read through the check itself, as test_service_contracts.py reads SVC-82's: a copy of this checkout (architecture.py) with stand-ins, and the check run on it. Two copies, made once for the module:
- BREAKING: every stand-in below with its breaking line;
- ALLOWED: the same stand-ins, each with a line in its place that does the like and may (same files, same line numbers), and what the requirement does not hold: a comment, a docstring and test
  code that do or name all of it.
The check passes on ALLOWED, so what it fails on in BREAKING is those lines."""
from __future__ import annotations

import json

import pytest

from acceptance import architecture as arch

# A run's hook finds its plan's files by the variables that the plan sets (USR-03, AUTH-24): these are what it may open.
PLANNED = 'open(os.path.join(run.env["SANDBOX_SETTINGS_DIR"], "auth.json")).read()'
CERTIFICATES = 'os.listdir(run.env["SANDBOX_HOST_CERTIFICATES"])'
SETTINGS = 'Path.home() / ".config/claude-sandbox/%s"'
OF_THE_RUNS_HOME = 'Path(run.env["HOME"], "%s")'
GCLOUD = ".config/gcloud/application_default_credentials.json"

# {id: (the stand-in's file, or "plugin" or "agent" for a plugin's or an agent's own start(run), "+setting" with a setting that names a path by the variable {var}, or "+" and a file of the checkout's own that
# it is appended to; its breaking line, the line in its place)}
STAND_INS = {
    # what the version before had the user's executor read: nobody does any more, the code that works a plan or a project's catalog out among it
    "executor-the-settings": ("src/interfaces/driver/host/stand_in_usr.py", f"({SETTINGS % 'settings.json'}).read_text()", f"str({SETTINGS % 'settings.json'})"),
    "executor-the-projects-listed": ("src/interfaces/driver/host/stand_in_usr_b.py", f"list(({SETTINGS % 'projects'}).iterdir())", f"print({SETTINGS % 'projects'})"),
    "executor-the-authentications-saved": ("src/interfaces/driver/host/stand_in_usr_c.py", f'({SETTINGS % "auth.json"}).write_text("{{}}")', f"str({SETTINGS % 'auth.json'})"),
    "executor-googles-login-of-the-host": ("src/interfaces/driver/host/stand_in_usr_d.py", f'open(Path.home() / "{GCLOUD}").read()', f'print(Path.home() / "{GCLOUD}")'),
    "executor-googles-login-by-its-variable": ("src/interfaces/driver/host/stand_in_usr_e.py", 'open(os.environ["GOOGLE_APPLICATION_CREDENTIALS"]).read()', 'print(os.environ["GOOGLE_APPLICATION_CREDENTIALS"])'),
    "executor-gclouds-directory-by-its-variable": ("src/interfaces/driver/host/stand_in_usr_f.py", 'os.listdir(os.environ["CLOUDSDK_CONFIG"])', 'print(os.environ["CLOUDSDK_CONFIG"])'),
    # the services
    "service-the-authentications-at-their-old-place": ("src/services/credentials/host/stand_in_usr.py", f"({SETTINGS % 'auth.json'}).read_text()", f"str({SETTINGS % 'auth.json'})"),
    "service-the-settings-directory-by-its-variable": ("src/services/sandbox/host/stand_in_usr.py", 'os.listdir(os.environ["SANDBOX_SETTINGS_DIR"])', 'print(os.environ["SANDBOX_SETTINGS_DIR"])'),
    "service-a-look-at-a-projects-file": ("src/services/poll/host/stand_in_usr.py", 'os.stat(os.path.expanduser("~/.config/claude-sandbox/projects/p.json"))',
                                          'str(os.path.expanduser("~/.config/claude-sandbox/projects/p.json"))'),
    "service-an-agents-own-login": ("src/services/agent/host/stand_in_usr.py", 'open(os.path.expanduser("~/.claude/.credentials.json")).read()', 'print(os.path.expanduser("~/.claude/.credentials.json"))'),
    "service-googles-login-of-the-host": ("src/services/credproxy/host/stand_in_usr.py", f'open(Path.home() / "{GCLOUD}").read()', f'print(Path.home() / "{GCLOUD}")'),
    # the drivers, run.sh's own code but for its export and import
    "run-sh-the-settings": ("drivers/cli/stand_in_usr.py", f"({SETTINGS % 'roles.json'}).read_text()", f"str({SETTINGS % 'roles.json'})"),
    "run-sh-a-project-file-that-a-variable-names": ("+drivers/cli/main.py", 'open(os.environ["PROJECT_CONFIG_FILE"]).read()', 'print(os.environ.get("PROJECT_CONFIG_FILE"))'),
    "web-a-projects-file-saved": ("drivers/web/infra/stand_in_usr.py", f'({SETTINGS % "projects/p.json"}).write_text("{{}}")', f"str({SETTINGS % 'projects/p.json'})"),
    "orchestrator-the-roles": ("+drivers/orchestrator/main.py", f"({SETTINGS % 'roles.json'}).read_text()", f"str({SETTINGS % 'roles.json'})"),
    # a plugin's and an agent's code, in a run and without one
    "hook-the-authentications-at-their-old-place": ("plugin", OF_THE_RUNS_HOME % ".config/claude-sandbox/auth.json" + ".read_text()", PLANNED),
    "hook-another-file-of-the-home": ("plugin", OF_THE_RUNS_HOME % ".ssh/config" + ".read_text()", f"str({OF_THE_RUNS_HOME % '.ssh/config'})"),
    "hook-googles-login-of-the-host": ("plugin", OF_THE_RUNS_HOME % GCLOUD + ".read_text()", f"str({OF_THE_RUNS_HOME % GCLOUD})"),
    "agents-hook-the-agents-directory-in-the-home": ("agent", f"list({OF_THE_RUNS_HOME % '.claude'}.iterdir())", f"str({OF_THE_RUNS_HOME % '.claude'})"),
    "agents-program-the-agents-login-in-the-home": ("agents/usr01-program/host/stand_in_usr.py", '(Path.home() / ".claude/.credentials.json").read_text()', 'str(Path.home() / ".claude/.credentials.json")'),
    "hook-a-path-a-setting-names": ("plugin+setting", 'open(os.path.join(run.env["{var}"], "ca.pem")).read()', 'run.pass_value("WHERE", run.env["{var}"])'),
    "agents-hook-a-path-a-setting-names": ("agent+setting", 'os.listdir(run.env["{var}"])', 'run.pass_value("WHERE", run.env["{var}"])'),
}

UNCHECKED = '''"""Reads ~/.config/claude-sandbox/auth.json, or ~/.claude/.credentials.json."""


def main():
    """open(os.path.expanduser("~/.config/claude-sandbox/auth.json"))"""
    # (Path.home() / ".config/claude-sandbox/projects").iterdir()
    return None
'''
TEST_CODE = '''import os
from pathlib import Path


def test_x():
    assert not (Path.home() / ".config/claude-sandbox/auth.json").exists()
    assert not os.path.exists(os.path.expanduser("~/.claude/.credentials.json"))
'''


def variable(key: str) -> str:
    return "STAND_IN_" + key.upper().replace("-", "_") + "_DIR"


def manifest(root, kind: str, name: str, **more) -> None:
    file = root / kind / name / ("plugin.json" if kind == "plugins" else "agent.json")
    file.write_text(json.dumps({**json.loads(file.read_text()), **more}))


def build(root, breaking: bool) -> dict[str, arch.Placed]:
    """The stand-ins in the copy at `root`: {id: where its line is}."""
    placed = {}
    arch.agent(root, "usr01-program", "pass")
    for key, (rel, line, instead) in STAND_INS.items():
        said, name, var = (line if breaking else instead), f"usr01-{key}", variable(key)
        said = said.replace("{var}", var)
        kind, _, setting = rel.partition("+")
        if kind in ("plugin", "agent"):
            placed[key] = (arch.plugin if kind == "plugin" else arch.agent)(root, name, said)
            if setting:
                manifest(root, f"{kind}s", name, settings=[{"key": "dir", "env": var, "type": "path", "label": "Directory", "description": "A stand-in's (USR-01)."}])
        else:
            placed[key] = arch.append(root, rel[1:], said) if rel.startswith("+") else arch.module(root, rel, said)
    # In both copies: hooks that open what their plan has, the host's certificates where the manifest asks for them; and what is no code of the sandbox's.
    arch.plugin(root, "usr01-planned", PLANNED)
    arch.plugin(root, "usr01-certificates", CERTIFICATES)
    manifest(root, "plugins", "usr01-certificates", hostCertificates=True)
    arch.plugin(root, "usr01-unchecked", "pass")
    arch.write(root / "plugins/usr01-unchecked/host/reach.py", UNCHECKED)
    arch.write(root / "plugins/usr01-unchecked/tests/unit/test_reach.py", TEST_CODE)
    return placed


@pytest.fixture(scope="module")
def allowed(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("allowed"))
    return build(root, breaking=False), arch.run_check(root)


@pytest.fixture(scope="module")
def breaking(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("breaking"))
    return build(root, breaking=True), arch.run_check(root)


def test_USR_01_the_check_passes_on_the_like_that_may_and_on_comments_and_tests(allowed):
    """USR-01: code that names a place in the home and opens nothing there; a hook that opens what its plan has, in the directories that the plan's variables name (AUTH-24, USR-03); and comments, docstrings and test code pass the check."""
    _, verdict = allowed
    assert verdict.code == 0, verdict.out[-6000:]


@pytest.mark.parametrize("key", STAND_INS)
def test_USR_01_the_check_fails_naming_the_file_and_the_line(key, breaking):
    """USR-01: code of a service, a driver, the driver interface (the jobs of the stack's executor among it), a plugin or an agent that opens, saves, lists or looks at a file or a directory of the user's home (the
    settings directory of the version before, an agent's own directory, gcloud's), at its place or by a variable that names one, or a path that a setting names: the check fails, naming the file and the line."""
    placed, verdict = breaking
    where, line = placed[key], STAND_INS[key][1]
    assert verdict.code != 0, f"USR-01: the check passes, though {where.path}:{where.line} has `{line}`"
    assert verdict.names(where.path, where.line), (
        f"USR-01: the check does not name {where.path}:{where.line} (`{line}`):\n"
        + "\n".join(s for s in verdict.out.splitlines() if where.path in s)[-3000:])


def test_USR_01_the_check_names_nothing_that_may(breaking):
    """USR-01: beside the lines that break it, the check of BREAKING names neither a hook that opens what its plan has nor what only names the user's files."""
    _, verdict = breaking
    assert verdict.code != 0, "USR-01: the check passes on the breaking stand-ins"
    for path in ("plugins/usr01-planned/plugin.py", "plugins/usr01-certificates/plugin.py", "plugins/usr01-unchecked/"):
        named = [s for s in verdict.out.splitlines() if f"{path}:" in s or (path.endswith("/") and path in s and ".py:" in s)]
        assert not named, f"USR-01: {path} is named, which may:\n" + "\n".join(named)[:2000]
