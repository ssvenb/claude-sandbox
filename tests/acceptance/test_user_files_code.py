"""The checks of stage 4's part 4.2, and of stage 5's steps 5.4 and 5.5, on the code (REQUIREMENTS.md › Services › A run's plan and the user's own files): what
`tests/unit/test_architecture.py` fails on, naming the file and the line, and `tests/unit/test_manifests.py`, naming the
manifest and the entry:

    USR-01   code of a service, of a run's process or of a run's executor (its job: the plugins' and the agent's hooks) that
             reads the settings directory, the projects directory or a path a setting names, other than in its plan; and code of a driver: from step 5.4 on
             run.sh's own and the driver interface's part that asks for a run, `sessions.py`; from step 5.5 on the web UI's and the orchestrator
             driver's, and what they have of the driver interface: `delegation.py` (the orchestrator driver's) and `records.py` (the runs' records)
    USR-08   a `hostFiles` or `userFiles` entry, of a manifest or of the core's kernel.json, without a variable (a `userFiles` entry with a `default` may leave it out), of
             another kind than `file` and `directory`, or of a variable that another manifest's `hostFiles` declares, or a `userFiles` entry whose `writes` lead out of it

Read through the checks themselves, as test_service_contracts.py reads SVC-82's: a copy of this checkout (architecture.py) with
stand-ins, and the check run on it. Two copies for each check, made once for the module:
- BREAKING: every stand-in below with its breaking line;
- ALLOWED: the same stand-ins, each with a line in its place that does the like and may (same files, same line numbers), and
  what these requirements do not hold: a comment, a docstring and test code that do or name all of it.
The check passes on ALLOWED, so what it fails on in BREAKING is those lines.

The run's process and the run's job are known here by the modules that are theirs in the driver interface today: `run_job.py` (the run
as its process has it) and `stages.py` (its job's hooks)."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from support.harness import REPO

from acceptance import architecture as arch

# A run's hook finds its plan's files by the variables the plan sets (USR-03): these are what it may open.
PLANNED = 'open(os.path.join(run.env["SANDBOX_SETTINGS_DIR"], "auth.json")).read()'
AT_HOME = 'Path(run.env["HOME"], ".config/claude-sandbox", "%s")'
ENVIRONMENT = '(Path.home() / ".config/claude-sandbox/environment").read_text()'  # a service's, for CLAUDE_SANDBOX_LOG (SVC-07)

# {id: (the stand-in's file, or "plugin" or "agent" for a plugin's or an agent's own start(run), or "+" and a file of the
# checkout's own that it is appended to; its breaking line, the line in its place)}
STAND_INS = {
    # a service: the settings directory by its variable, or at its default place; opened, or looked at for a change
    "service-the-authentication-file": ("src/services/credproxy/host/stand_in_usr.py",
                                        'open(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json")).read()',
                                        'print(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json"))'),
    "service-the-authentication-file-of-a-runs-environment": ("src/services/credproxy/host/stand_in_usr_b.py",
                                                              'env = {}; open(os.path.join(env.get("SANDBOX_SETTINGS_DIR"), "auth.json")).read()',
                                                              'env = {}; print(os.path.join(env.get("SANDBOX_SETTINGS_DIR"), "auth.json"))'),
    "service-the-settings-at-their-place": ("src/services/poll/host/stand_in_usr.py",
                                            '(Path.home() / ".config/claude-sandbox/settings.json").read_text()', ENVIRONMENT),
    "service-a-look-at-a-projects-file": ("src/services/poll/host/stand_in_usr_b.py",
                                          'os.stat(os.path.expanduser("~/.config/claude-sandbox/projects/p.json"))',
                                          'str(os.path.expanduser("~/.config/claude-sandbox/projects/p.json"))'),
    "service-the-projects-listed": ("src/services/credentials/host/stand_in_usr.py",
                                    'os.listdir(Path.home() / ".config/claude-sandbox" / "projects")', ENVIRONMENT),
    # the run's process and the run's job, in the driver interface
    "runs-process-the-authentication-file": ("+src/interfaces/driver/host/run_job.py",
                                             'open(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json")).read()',
                                             'print(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json"))'),
    "runs-process-the-settings-at-their-place": ("+src/interfaces/driver/host/stages.py",
                                                 '(Path.home() / ".config/claude-sandbox/roles.json").read_text()',
                                                 'str(Path.home() / ".config/claude-sandbox/roles.json")'),
    # what a driver starts a run with (step 5.4): the user's executor works the plan out, so neither run.sh nor who asks for a run for any driver reads them
    "run-sh-the-authentication-file": ("+drivers/cli/main.py",
                                       'open(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json")).read()',
                                       'print(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json"))'),
    "run-sh-a-module-of-its-own": ("drivers/cli/stand_in_usr.py", '(Path.home() / ".config/claude-sandbox/roles.json").read_text()', 'str(Path.home() / ".config/claude-sandbox/roles.json")'),
    "asking-for-a-run-the-projects-listed": ("+src/interfaces/driver/host/sessions.py", 'os.listdir(Path.home() / ".config/claude-sandbox" / "projects")', 'str(Path.home() / ".config/claude-sandbox" / "projects")'),
    # the web UI and the orchestrator driver (step 5.5): the settings they show, save and go by are the user's executor's to read and write (USR-19)
    "web-the-settings-read": ("drivers/web/domain/stand_in_usr.py", 'open(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "settings.json")).read()', 'print(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "settings.json"))'),
    "web-a-projects-file-saved": ("drivers/web/infra/stand_in_usr.py", 'Path(os.environ["SANDBOX_SETTINGS_DIR"], "projects", "p.json").write_text("{}")', 'str(Path(os.environ["SANDBOX_SETTINGS_DIR"], "projects", "p.json"))'),
    "web-a-projects-file-removed": ("drivers/web/api/stand_in_usr.py", '(Path.home() / ".config/claude-sandbox/projects/p.json").unlink()', 'str(Path.home() / ".config/claude-sandbox/projects/p.json")'),
    "web-the-projects-listed": ("+drivers/web/main.py", 'os.listdir(Path.home() / ".config/claude-sandbox" / "projects")', 'str(Path.home() / ".config/claude-sandbox" / "projects")'),
    "web-the-roles-by-the-driver-interface": ("drivers/web/domain/stand_in_usr_b.py", 'scopes.load_roles(dict(os.environ))', 'str("scopes.load_roles(dict(os.environ))")'),
    "web-the-authentications-by-the-driver-interface": ("drivers/web/domain/stand_in_usr_c.py", 'auth.load(dict(os.environ))', 'str("auth.load(dict(os.environ))")'),
    "orchestrator-the-roles": ("+drivers/orchestrator/main.py", 'open(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "roles.json")).read()', 'print(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "roles.json"))'),
    "orchestrator-the-roles-by-the-driver-interface": ("drivers/orchestrator/stand_in_usr.py", 'scopes.load_roles(dict(os.environ))', 'str("scopes.load_roles(dict(os.environ))")'),
    "orchestrators-interface-the-projects-listed": ("+src/interfaces/driver/host/delegation.py", 'os.listdir(Path.home() / ".config/claude-sandbox" / "projects")', 'str(Path.home() / ".config/claude-sandbox" / "projects")'),
    "drivers-records-the-settings": ("+src/interfaces/driver/host/records.py", 'open(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "settings.json")).read()', 'print(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "settings.json"))'),
    # a run's hooks: past the variables of the plan, by the place the files have on the user's machine
    "hook-the-authentication-file-at-its-place": ("plugin", AT_HOME % "auth.json" + ".read_text()", PLANNED),
    "hook-the-projects-directory": ("plugin", f"list({AT_HOME % 'projects'}.iterdir())", f"str({AT_HOME % 'projects'})"),
    "agents-hook-the-authentication-file-at-its-place": ("agent", AT_HOME % "auth.json" + ".read_text()", PLANNED),
    # a path a setting names, which the plan does not carry: its manifest declares no `hostFiles` of it (SETTING, below)
    "hook-a-path-a-setting-names": ("plugin+setting", 'open(os.path.join(run.env["{var}"], "ca.pem")).read()',
                                    'run.pass_value("WHERE", run.env["{var}"])'),
    "agents-hook-a-path-a-setting-names": ("agent+setting", 'os.listdir(run.env["{var}"])', 'run.pass_value("WHERE", run.env["{var}"])'),
}

UNCHECKED = '''"""Reads ~/.config/claude-sandbox/auth.json, or auth.json in SANDBOX_SETTINGS_DIR."""


def main():
    """open(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json"))"""
    # Path.home() / ".config/claude-sandbox/projects"
    return None
'''
TEST_CODE = '''import os
from pathlib import Path


def test_x():
    assert not (Path.home() / ".config/claude-sandbox/auth.json").exists()
    assert not os.path.exists(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json"))
'''


def variable(key: str) -> str:
    return "STAND_IN_" + key.upper().replace("-", "_").replace("'", "") + "_DIR"


def declared(root, kind: str, name: str, var: str, host_files: bool) -> None:
    """The stand-in's manifest with a setting that names a path by the variable `var`, and with `host_files` the entry of `hostFiles`
    that has the plan carry it (USR-03)."""
    file = root / kind / name / ("plugin.json" if kind == "plugins" else "agent.json")
    manifest = json.loads(file.read_text())
    manifest["settings"] = [{"key": "dir", "env": var, "type": "path", "label": "Directory", "description": "A stand-in's (USR-01)."}]
    if host_files:
        manifest["hostFiles"] = [{"env": var, "default": f"/usr/share/{name}", "kind": "directory"}]
    file.write_text(json.dumps(manifest))


def importing(root, rel: str, module: str) -> None:
    """The stand-in at `rel` has the driver interface's `module`, imported on a line that it has: its lines keep their numbers."""
    file = root / rel
    file.write_text(file.read_text().replace("from pathlib import Path\n", f"from pathlib import Path; from interfaces.driver.host import {module}\n", 1))


def build(root, breaking: bool) -> dict[str, arch.Placed]:
    """The stand-ins in the copy at `root`: {id: where its line is}."""
    placed = {}
    for key, (rel, line, instead) in STAND_INS.items():
        said, name, var = (line if breaking else instead), f"usr01-{key}", variable(key)
        said = said.replace("{var}", var)
        kind, _, setting = rel.partition("+")
        if kind in ("plugin", "agent"):
            placed[key] = (arch.plugin if kind == "plugin" else arch.agent)(root, name, said)
            if setting:
                declared(root, f"{kind}s", name, var, host_files=False)
        else:
            placed[key] = arch.append(root, rel[1:], said) if rel.startswith("+") else arch.module(root, rel, said)
            if key.endswith("-by-the-driver-interface") and breaking:
                importing(root, rel, said.split(".")[0])
    # In both copies: a hook that opens what a setting names where its manifest has the plan carry it.
    arch.plugin(root, "usr01-planned", 'open(os.path.join(run.env["STAND_IN_PLANNED_DIR"], "ca.pem")).read()')
    declared(root, "plugins", "usr01-planned", "STAND_IN_PLANNED_DIR", host_files=True)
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
    """USR-01: a service that hands on the settings directory's path as a text or reads the environment file; a hook that opens
    auth.json in the plan's settings directory (SANDBOX_SETTINGS_DIR), or what `hostFiles` had the plan carry; and comments, docstrings and test code that name them, pass the check."""
    _, verdict = allowed
    assert verdict.code == 0, verdict.out[-6000:]


@pytest.mark.parametrize("key", STAND_INS)
def test_USR_01_the_check_fails_naming_the_file_and_the_line(key, breaking):
    """USR-01: a service, the run's process, the run's job, or a driver's (run.sh's, the web UI's, the orchestrator driver's, and what they have of the driver interface) that opens, saves, removes, lists or looks at the settings directory or the
    projects directory (by its variable, or at its place under HOME), and a plugin's or the agent's hook that does so past its plan,
    or opens a path a setting names that `hostFiles` does not declare: the check fails, naming the file and the line."""
    placed, verdict = breaking
    where, line = placed[key], STAND_INS[key][1]
    assert verdict.code != 0, f"USR-01: the check passes, though {where.path}:{where.line} has `{line}`"
    assert verdict.names(where.path, where.line), (
        f"USR-01: the check does not name {where.path}:{where.line} (`{line}`):\n"
        + "\n".join(s for s in verdict.out.splitlines() if where.path in s)[-3000:])


def test_USR_01_the_check_names_nothing_that_may(breaking):
    """USR-01: beside the lines that break it, the check of BREAKING does not name the hook whose manifest has
    the plan carry what it opens, nor what only names the user's files."""
    _, verdict = breaking
    assert verdict.code != 0, "USR-01: the check passes on the breaking stand-ins"
    for path in ("plugins/usr01-planned/plugin.py", "plugins/usr01-unchecked/"):
        named = [s for s in verdict.out.splitlines() if f"{path}:" in s or (path.endswith("/") and path in s and ".py:" in s)]
        assert not named, f"USR-01: {path} is named, which may:\n" + "\n".join(named)[:2000]


# --- USR-08 ----------------------------------------------------------------------------------------------------------------

MANIFESTS = "tests/unit/test_manifests.py"
# {id: the `hostFiles` entry, its default a text of its own by which a failure's message can name an entry that has no variable}
ENTRIES = {
    "no-variable": {"default": "/stand-in/no-variable", "kind": "file"},
    "an-empty-variable": {"env": "", "default": "/stand-in/an-empty-variable", "kind": "file"},
    "another-kind": {"env": "STAND_IN_SOCKET", "default": "/stand-in/another-kind", "kind": "socket"},
    "no-kind": {"env": "STAND_IN_NO_KIND", "default": "/stand-in/no-kind"},
    "another-plugins-host-file": {"env": "STAND_IN_SHARED", "default": "/stand-in/another-plugins-host-file", "kind": "file"},
    "the-cores-host-file": {"env": "GOOGLE_APPLICATION_CREDENTIALS", "default": "/stand-in/the-cores-host-file", "kind": "file"},
}
# {id: the `userFiles` entry of an agent's manifest}: what an agent's code may have copied, read under a lock or written of the user's own agent's (USR-17).
USERS = {
    "neither-variable-nor-default": {"kind": "directory", "writes": ["stand-in-of-nowhere"]},
    "another-kind-of-users": {"env": "STAND_IN_USERS_SOCKET", "default": "/stand-in/another-kind-of-users", "kind": "socket"},
    "no-kind-of-users": {"default": "/stand-in/no-kind-of-users"},
    "a-host-files-variable": {"env": "STAND_IN_SHARED", "default": "/stand-in/a-host-files-variable", "kind": "file"},
    "the-cores-variable": {"env": "GOOGLE_APPLICATION_CREDENTIALS", "default": "/stand-in/the-cores-variable", "kind": "file"},
    "writes-an-absolute-path": {"env": "STAND_IN_ABSOLUTE", "default": "/stand-in/absolute", "kind": "directory", "writes": ["ok.json", "/etc/passwd"]},
    "writes-out-of-it": {"env": "STAND_IN_OUT", "default": "/stand-in/out", "kind": "directory", "writes": ["../.bashrc"]},
    "writes-out-of-it-within": {"env": "STAND_IN_WITHIN", "default": "/stand-in/within", "kind": "directory", "writes": ["a/../../b"]},
}


# And entries of the core's own (USR-11's file is declared there), each of which is none.
KERNEL = "src/interfaces/driver/host/kernel.json"
CORES = {
    "no-variable": {"default": "/stand-in/kernel/no-variable", "kind": "file"},
    "another-kind": {"env": "STAND_IN_KERNEL_SOCKET", "default": "/stand-in/kernel/another-kind", "kind": "socket"},
}


OWNER = "agents/deepseek/agent.json"  # an agent that declares none itself


def users_files(root, *entries: dict) -> None:
    """OWNER with `entries`, its `userFiles`: a shipped agent's manifest, since the check holds the agents there are to what each of them takes."""
    found = json.loads((root / OWNER).read_text())
    (root / OWNER).write_text(json.dumps({**found, "userFiles": list(entries)}))


def with_host_files(root, name: str, *entries: dict, settings=()) -> str:
    """A stand-in plugin whose manifest is well formed but for `entries`, its `hostFiles`: its path."""
    rel = f"plugins/{name}/plugin.json"
    arch.write(root / rel, json.dumps({"name": name, "title": f"Stand-in {name}", "description": "A stand-in (USR-08).", "priority": 50,
                                       "settings": list(settings), "hostFiles": list(entries)}))
    return rel


def check_manifests(root) -> arch.Verdict:
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)  # the check reads the scripts' modes in git too
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_"))}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-vv", "--tb=short", "-p", "no:cacheprovider", MANIFESTS], cwd=root,
                          env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    return arch.Verdict(done.returncode, done.stdout + done.stderr)


@pytest.fixture(scope="module")
def manifests(tmp_path_factory):
    """({id: its manifest}, the check on the checkout with every entry of ENTRIES, each in a manifest of its own)."""
    root = arch.copy_checkout(tmp_path_factory.mktemp("manifests"))
    with_host_files(root, "usr08-owner", {"env": "STAND_IN_SHARED", "default": "/stand-in/owner", "kind": "file"})
    placed = {key: with_host_files(root, f"usr08-{key}", entry) for key, entry in ENTRIES.items()}
    users_files(root, *USERS.values())
    kernel = json.loads((root / KERNEL).read_text())
    kernel["hostFiles"] = [*kernel.get("hostFiles", []), *CORES.values()]
    (root / KERNEL).write_text(json.dumps(kernel))
    return placed, check_manifests(root)


def test_USR_08_the_check_passes_on_entries_of_both_kinds_and_on_a_setting_of_the_manifests_own(tmp_path):
    """USR-08: a manifest whose `hostFiles` declare a file and a directory, one by the variable of a setting of its own (the user
    says where it is, as ca-certs' directory), passes; and so does an agent's whose `userFiles` name a file by a default place alone, a directory by a variable alone, or by both, with what
    may be written in it."""
    root = arch.copy_checkout(tmp_path / "sound")
    with_host_files(root, "usr08-sound", {"env": "STAND_IN_FILE", "default": "~/.config/stand-in.json", "kind": "file"},
                    {"env": "STAND_IN_DIR", "default": "/usr/share/stand-in", "kind": "directory"},
                    settings=[{"key": "dir", "env": "STAND_IN_DIR", "type": "path", "label": "Directory"}])
    users_files(root, {"default": "~/.stand-in.json", "kind": "file"}, {"env": "STAND_IN_HOME", "kind": "directory"},
                {"env": "STAND_IN_BOTH", "default": "~/.stand-in", "kind": "directory", "writes": ["login.json", "a/b..c.json"]})
    verdict = check_manifests(root)
    assert verdict.code == 0, verdict.out[-6000:]


@pytest.mark.parametrize("key", ENTRIES)
def test_USR_08_an_entry_that_is_none_fails_the_check_naming_the_manifest_and_the_entry(key, manifests):
    """USR-08: an entry that names no variable, a kind other than `file` and `directory`, or a variable another manifest's
    `hostFiles` declare, the core's kernel.json's among them: the check fails, naming the manifest and the entry (its variable, or the
    default path of one that has none)."""
    placed, verdict = manifests
    entry, name = ENTRIES[key], f"usr08-{key}"
    assert verdict.code != 0, f"USR-08: the check passes, though {placed[key]} has the entry {entry}"
    found = [s for s in verdict.out.splitlines() if name in s and (entry["default"] in s or entry.get("env") and entry["env"] in s)]
    assert found, f"USR-08: no line of the check names {placed[key]} and its entry {entry}:\n" \
        + "\n".join(s for s in verdict.out.splitlines() if name in s)[-3000:]


@pytest.mark.parametrize("key", USERS)
def test_USR_08_a_userFiles_entry_that_is_none_fails_the_check_naming_the_manifest_and_the_entry(key, manifests):
    """USR-08, USR-17: an agent's `userFiles` entry that names neither a variable nor a default place, another kind, a variable some manifest's `hostFiles` declare (whose file would be in the plan), or in `writes` a path that is
    absolute or holds `..`: the check fails, naming the manifest and the entry (its variable, its default place, or what it says it writes)."""
    _, verdict = manifests
    entry = USERS[key]
    assert verdict.code != 0, f"USR-08: the check passes, though {OWNER} has the entry {entry}"
    by = [entry.get("env"), entry.get("default"), *entry.get("writes", [])]
    found = [s for s in verdict.out.splitlines() if "deepseek" in s and any(b in s for b in by if b)]
    assert found, f"USR-08: no line of the check names {OWNER} and its entry {entry}:\n" + "\n".join(s for s in verdict.out.splitlines() if "deepseek" in s)[-3000:]


def test_USR_17_AGS_14_AGS_15_the_shipped_agents_declare_what_of_the_users_they_use():
    """USR-17, AGS-15 (ARCHITECTURE.md, `userFiles`): claude its config directory, in which its login alone may be written, and ~/.claude.json; copilot its config directory, in which nothing may be; deepseek nothing."""
    declared = {f.parent.name: json.loads(f.read_text()).get("userFiles", []) for f in REPO.glob("agents/*/agent.json")}
    assert declared["claude"] == [{"env": "CLAUDE_HOME_DIR", "default": "~/.claude", "kind": "directory", "writes": [".credentials.json"]}, {"default": "~/.claude.json", "kind": "file"}], declared
    assert declared["copilot"] == [{"env": "COPILOT_HOME_DIR", "default": "~/.copilot", "kind": "directory"}] and declared["deepseek"] == [], declared


@pytest.mark.parametrize("key", CORES)
def test_USR_08_an_entry_of_the_cores_that_is_none_fails_the_check_naming_it(key, manifests):
    """USR-08: the core's kernel.json is one of the manifests: an entry of its `hostFiles` that names no variable, or another kind, fails the check, naming the
    kernel and the entry."""
    _, verdict = manifests
    entry = CORES[key]
    assert verdict.code != 0, f"USR-08: the check passes, though {KERNEL} has the entry {entry}"
    found = [s for s in verdict.out.splitlines() if "kernel" in s.replace(entry["default"], "") and (entry["default"] in s or entry.get("env") and entry["env"] in s)]
    assert found, f"USR-08: no line of the check names the kernel and its entry {entry}:\n" \
        + "\n".join(s for s in verdict.out.splitlines() if "/stand-in/kernel" in s)[-3000:]


def test_USR_11_USR_08_the_core_alone_declares_googles_application_default_credentials():
    """USR-11: the core's kernel.json declares the file once, with the type of the entry that has a run get it; no plugin's or agent's manifest does."""
    declared = json.loads((REPO / KERNEL).read_text()).get("hostFiles", [])
    mine = [e for e in declared if e.get("env") == "GOOGLE_APPLICATION_CREDENTIALS"]  # where its default leads: src/interfaces' test_run_plan.py
    assert len(mine) == 1 and mine[0]["default"].endswith("/application_default_credentials.json") and (mine[0]["kind"], mine[0]["authType"]) == ("file", "gcp-service-account"), \
        f"USR-11: {KERNEL} declares {declared}"
    others = [str(f.relative_to(REPO)) for kind in ("plugins/*/plugin.json", "agents/*/agent.json") for f in REPO.glob(kind)
              if any(e.get("env") == "GOOGLE_APPLICATION_CREDENTIALS" for e in json.loads(f.read_text()).get("hostFiles", []))]
    assert not others, f"USR-11: declared by {others} too"
