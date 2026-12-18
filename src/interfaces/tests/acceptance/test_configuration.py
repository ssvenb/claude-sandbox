"""Acceptance tests of REQUIREMENTS.md's Configuration › Project file (CFG-01..03, CFG-08, CFG-11,
CFG-18, CFG-21..27), Settings › Target branch (SET-13, SET-37) and Settings › Environment (SET-31):
a run as a session starts it (the driver interface's run, which run.sh's session runs), on this
machine's settings directory, against the stand-in docker; what it says, its exit status, and the
sandbox it starts (its environment, the image's build args)."""
import json

import pytest

PROJECT_LINE = "📄 Project config: "


def used_project_file(done) -> str:
    lines = [line[len(PROJECT_LINE):].strip() for line in done.stdout.splitlines() if line.startswith(PROJECT_LINE)]
    assert lines, f"no project file said:\n{done.said}"
    return lines[-1]


# --- SET-31, CFG-01: the settings directory --------------------------------------------------------

def tell_apart(configured):
    """Settings each file of the directory gives the run, to see which files it read: the project file's
    permissions tool (PERMISSIONS_TOOLS), the role's target branch (TARGET_BRANCH), the group's
    profile, the system's group and profile, auth.json's "tok"."""
    configured.projects["p"]["plugins"] = {"permissions": {"tools": ["apt"]}}
    configured.roles["r"] = {"groupSettings": {"g": {"targetBranch": "dev"}}}


def read_all_of(done, where):
    done.ok()
    assert used_project_file(done) == str(where / "projects/p.json")
    assert done.env.get("PERMISSIONS_TOOLS") == "apt", done.env   # the project file's
    assert done.env.get("TARGET_BRANCH") == "dev", done.env       # roles.json's
    assert "👤 Agent profile: claude p" in done.stdout              # settings.json's and groups/g.json's
    assert "🔐 Authentication: tok" in done.stdout                  # auth.json's


def test_SET_31_CFG_01_the_sandbox_reads_every_file_from_SANDBOX_SETTINGS_DIR_at_its_fixed_name(configured, sb):
    """SET-31, CFG-01: SANDBOX_SETTINGS_DIR names the directory: settings.json, roles.json, auth.json,
    groups/g.json and projects/p.json are read there, the project file of `--project p` being
    projects/p.json; nothing is read from the default directory."""
    tell_apart(configured)
    elsewhere = configured.write(sb.tmp / "settings-dir")
    configured.write()  # the default directory: its files say otherwise
    (configured.dir / "projects/p.json").write_text(json.dumps({"group": "g", "plugins": {"permissions": {"tools": ["npm"]}}}))
    (configured.dir / "roles.json").write_text(json.dumps({"r": {"groupSettings": {"g": {"targetBranch": "default-dir"}}}}))
    done = configured.run("--project", "p", "--role", "r", write=False, SANDBOX_SETTINGS_DIR=str(elsewhere))
    read_all_of(done, elsewhere)


def test_SET_31_the_settings_directory_defaults_to_dot_config_claude_sandbox_whatever_XDG_CONFIG_HOME_says(configured, sb):
    """SET-31: without SANDBOX_SETTINGS_DIR, ~/.config/claude-sandbox; XDG_CONFIG_HOME, set to a
    directory whose claude-sandbox/ holds other settings, is not honoured."""
    tell_apart(configured)
    configured.write()
    xdg = sb.tmp / "xdg"
    other = configured.write(xdg / "claude-sandbox")
    (other / "roles.json").write_text(json.dumps({"r": {"groupSettings": {"g": {"targetBranch": "xdg"}}}}))
    (other / "settings.json").write_text(json.dumps({"groups": ["xdg-only"]}))
    (other / "auth.json").write_text(json.dumps({}))
    done = configured.run("--project", "p", "--role", "r", write=False, XDG_CONFIG_HOME=str(xdg))
    read_all_of(done, configured.dir)


@pytest.mark.parametrize("name", ["SANDBOX_PROJECTS_DIR", "SANDBOX_AUTH_FILE", "SANDBOX_SETTINGS_FILE",
                                  "SANDBOX_ROLES_FILE", "SANDBOX_GROUPS_DIR"])
def test_SET_31_a_variable_naming_one_file_or_directory_of_the_settings_is_not_honoured(configured, sb, name):
    """SET-31: SANDBOX_PROJECTS_DIR, SANDBOX_AUTH_FILE, SANDBOX_SETTINGS_FILE, SANDBOX_ROLES_FILE and
    SANDBOX_GROUPS_DIR, each set to a file or directory that says otherwise, change nothing: the run
    reads the settings directory's own files."""
    tell_apart(configured)
    configured.write()
    theirs = sb.tmp / "theirs"
    (theirs / "groups").mkdir(parents=True)
    (theirs / "projects").mkdir()
    (theirs / "projects/p.json").write_text(json.dumps({"group": "g", "plugins": {"permissions": {"tools": ["npm"]}}}))
    (theirs / "auth.json").write_text(json.dumps({"other": {"type": "claude-token", "token": "o"}}))  # no "tok"
    (theirs / "auth.json").chmod(0o600)
    (theirs / "settings.json").write_text(json.dumps({"groups": ["theirs"]}))
    (theirs / "roles.json").write_text(json.dumps({"r": {"groupSettings": {"g": {"targetBranch": "theirs"}}}}))
    (theirs / "groups/g.json").write_text(json.dumps({"agentProfile": "theirs"}))
    value = {"SANDBOX_PROJECTS_DIR": theirs / "projects", "SANDBOX_AUTH_FILE": theirs / "auth.json",
             "SANDBOX_SETTINGS_FILE": theirs / "settings.json", "SANDBOX_ROLES_FILE": theirs / "roles.json",
             "SANDBOX_GROUPS_DIR": theirs / "groups"}[name]
    done = configured.run("--project", "p", "--role", "r", write=False, **{name: str(value)})
    read_all_of(done, configured.dir)


# --- CFG-02: nowhere else -------------------------------------------------------------------------

LEAKED = {"PERMISSIONS_SUDO": "1", "PERMISSIONS_HOME_INSTALLS": "1", "REPO_URL": "https://example.com/env.git",
          "BASE_BRANCH": "from-env", "TARGET_BRANCH": "from-env", "VIRTUALIZATION_DOCKER": "1"}


def test_CFG_02_a_variable_of_the_environment_named_like_a_setting_sets_nothing(configured):
    """CFG-02: the variables settings are read from (permissions' PERMISSIONS_SUDO, git-workspace's
    REPO_URL and BASE_BRANCH, the target branch, …) set in the environment: no plugin runs for them,
    and the sandbox gets none of them."""
    done = configured.run("--project", "p", **LEAKED).ok()
    assert done.plugins == [], done.plugins
    assert not set(LEAKED) & set(done.env), done.env
    assert not set(LEAKED) & set(done.build_args), done.build_args


def test_CFG_02_a_dotenv_file_in_the_directory_started_from_or_in_the_checkout_sets_nothing(configured, own_checkout, sb):
    """CFG-02: a .env file in the directory the run is started in, and one in the sandbox's own
    directory (its checkout), with those settings: neither is read."""
    dotenv = "".join(f"{k}={v}\n" for k, v in LEAKED.items())
    (sb.cwd / ".env").write_text(dotenv)
    (own_checkout.root / ".env").write_text(dotenv)
    done = configured.run("--project", "p", command=own_checkout.command).ok()
    assert done.plugins == [], done.plugins
    assert not set(LEAKED) & set(done.env), done.env


def test_CFG_02_a_runs_set_of_a_settings_variable_is_taken(configured):
    """CFG-02 (with AUTH-08): `--set PERMISSIONS_SUDO=1`, a setting's variable, is that run's setting."""
    configured.projects["p"]["plugins"] = {"permissions": {"tools": ["apt"]}}
    done = configured.run("--project", "p", "--set", "PERMISSIONS_SUDO=1").ok()
    assert done.env.get("PERMISSIONS_SUDO") == "1", done.env


# --- CFG-03, CFG-21: --project ---------------------------------------------------------------------

def test_CFG_03_project_uses_the_projects_file_whatever_PROJECT_CONFIG_FILE_names(configured, sb):
    """CFG-03: `--project p` with PROJECT_CONFIG_FILE naming another project file: projects/p.json."""
    configured.projects["p"]["plugins"] = {"permissions": {"tools": ["apt"]}}
    other = sb.tmp / "other.json"
    other.write_text(json.dumps({"group": "g", "plugins": {"permissions": {"tools": ["npm"]}}}))
    done = configured.run("--project", "p", PROJECT_CONFIG_FILE=str(other)).ok()
    assert used_project_file(done) == str(configured.dir / "projects/p.json")
    assert done.env.get("PERMISSIONS_TOOLS") == "apt"


@pytest.mark.parametrize("name", ["nope", "a/b", ".hidden", "..", ""])
def test_CFG_21_a_project_with_no_file_stops_the_run_naming_the_file(configured, name):
    """CFG-21: no projects/<name>.json (or a name that is empty, holds a / or starts with a .): an
    error message naming the file, projects/<name>.json, and exit status 1."""
    (configured.dir / "projects").mkdir(parents=True)
    if name == "a/b":
        (configured.dir / "projects/a").mkdir()
        (configured.dir / "projects/a/b.json").write_text(json.dumps({"group": "g"}))
    done = configured.run("--project", name).refused()
    assert str(configured.dir / "projects") in done.stderr and f"{name}.json" in done.stderr, done.stderr


# --- CFG-22, CFG-23, CFG-24: --group ---------------------------------------------------------------

def test_CFG_22_group_starts_the_groups_own_run_with_no_project_file_whatever_PROJECT_CONFIG_FILE_names(configured):
    """CFG-22: `--group g` with PROJECT_CONFIG_FILE naming a project of the group, with a repo: the
    group's run, no project file read, no repo (CFG-04: the project file's `repo`), and git-workspace
    does not run."""
    configured.projects["p"]["repo"] = "https://example.com/p.git"  # CFG-04: the project file's own
    configured.projects["p"]["plugins"] = {"permissions": {"tools": ["apt"]}}
    configured.write()
    done = configured.run("--group", "g", PROJECT_CONFIG_FILE=str(configured.dir / "projects/p.json")).ok()
    assert "🗂️  Project group: g" in done.stdout, done.stdout
    assert PROJECT_LINE not in done.stdout
    assert not done.env.get("REPO_URL") and "PERMISSIONS_TOOLS" not in done.env, done.env
    assert "git-workspace" not in done.plugins


def test_CFG_23_a_group_that_is_not_one_of_the_systems_stops_the_run_naming_the_groups_there(configured):
    """CFG-23: an error message naming the system's groups, and exit status 1."""
    configured.system["groups"] = ["g", "second-group"]
    done = configured.run("--group", "nope").refused()
    assert "nope" in done.stderr and "g" in done.stderr and "second-group" in done.stderr, done.stderr


def test_CFG_24_project_and_group_together_stop_the_run(configured):
    """CFG-24: both given: an error message and exit status 1."""
    done = configured.run("--project", "p", "--group", "g").refused()
    assert done.stderr.strip()


# --- CFG-11, CFG-25: PROJECT_CONFIG_FILE -----------------------------------------------------------

def test_CFG_11_PROJECT_CONFIG_FILE_is_the_project_file_without_project_or_group(configured, sb):
    """CFG-11: a file outside the projects directory, named by PROJECT_CONFIG_FILE: the project file."""
    configured.write()
    mine = sb.tmp / "mine.json"
    mine.write_text(json.dumps({"group": "g", "plugins": {"permissions": {"tools": ["pip"]}}}))
    done = configured.run(write=False, PROJECT_CONFIG_FILE=str(mine)).ok()
    assert used_project_file(done) == str(mine)
    assert done.env.get("PERMISSIONS_TOOLS") == "pip"


@pytest.mark.parametrize("what", ["missing", "a directory"])
def test_CFG_25_PROJECT_CONFIG_FILE_naming_no_file_stops_the_run_naming_the_path(configured, sb, what):
    """CFG-25: PROJECT_CONFIG_FILE set to a path that is no file (none there, a directory), neither
    --project nor --group: an error message naming the path, exit status 1."""
    path = sb.tmp / "not-a-file"
    if what == "a directory":
        path.mkdir()
    done = configured.run(PROJECT_CONFIG_FILE=str(path)).refused()
    assert str(path) in done.stderr, done.stderr


# --- CFG-08: the repo -----------------------------------------------------------------------------

@pytest.mark.parametrize("repo", ["/home/me/repo", "./repo", "repo", "../repo.git", "~/src/repo", 5, ["https://x/r.git"]])
def test_CFG_08_a_repo_that_is_neither_none_nor_a_git_url_is_refused(configured, repo):
    """CFG-08: a path on this machine (or anything else that is no git URL) as the project file's
    `repo` (CFG-04): the run is refused."""
    configured.projects["p"]["repo"] = repo
    done = configured.run("--project", "p")
    assert done.returncode != 0, done.said
    assert not [c for c in done.calls if c[0] == "create"]
    assert "repo" in done.stderr, done.stderr


@pytest.mark.parametrize("repo", ["https://example.com/r.git", "ssh://git@example.com/r.git", "git@github.com:o/r.git",
                                  "file:///srv/r.git", "", "   "])
def test_CFG_08_a_git_url_or_none_is_taken(configured, repo):
    """CFG-08 (its other side), CFG-04: the project file's `repo` `<scheme>://…`, `<user>@<host>:…`,
    or none (empty, only blanks): REPO_URL."""
    configured.projects["p"]["repo"] = repo
    done = configured.run("--project", "p").ok()
    assert done.env.get("REPO_URL", "") == repo.strip()


# --- CFG-18: each setting in its own file ----------------------------------------------------------

CASES = {
    # file: (where the key is put, the key, a word of the file it belongs in)
    "agent in the project file": ("project", {"agent": "claude"}, "agent", "group"),
    "agentVersion in the project file": ("project", {"agentVersion": "1.2.3"}, "agentVersion", "profile"),
    "a role's targetBranch in the group's file": ("group", {"targetBranch": "dev"}, "targetBranch", "role"),
    "a project's repo in the role's part": ("role", {"repo": "https://x/r.git"}, "repo", "project"),  # CFG-04: the sandbox's own
    "a group's branchPrefix in the project file": ("project", {"branchPrefix": "x"}, "branchPrefix", "group"),  # SET-23
    "a role's orchestrates in the group's file": ("group", {"orchestrates": True}, "orchestrates", "role"),  # ORC-219
    "a group's agentProfile in settings.json": ("system", {"agentProfile": "p"}, "agentProfile", "group"),
    "a group's branchGuard in the project file": ("project", {"plugins": {"git-workspace": {"branchGuard": False}}}, "branchGuard", "group"),
    "a profile's auth outside a profile in settings.json": ("system", {"agents": {"claude": {"auth": "tok"}}}, "auth", "profile"),
}


@pytest.mark.parametrize("case", list(CASES))
def test_CFG_18_a_setting_in_another_file_than_its_owner_declares_refuses_the_file_naming_key_and_file(configured, case):
    """CFG-18: a file of the run's configuration setting what its owner declares for another (or a
    profile setting outside a profile): the run is refused, naming the key and the file it belongs in."""
    scope, setting, key, belongs = CASES[case]
    target = {"project": configured.projects["p"], "group": configured.groups["g"], "system": configured.system,
              "role": configured.roles["r"].setdefault("groupSettings", {}).setdefault("g", {})}[scope]
    for k, v in setting.items():
        target[k] = {**target.get(k, {}), **v} if isinstance(v, dict) else v
    done = configured.run("--project", "p", "--role", "r").refused()
    assert key in done.stderr and belongs in done.stderr.split(key, 1)[1], done.stderr


# --- CFG-26, CFG-27: keys no owner declares ------------------------------------------------------

UNDECLARED = {
    # file: (where the key is put, the setting, the undeclared key)
    "top level of the group's file": ("group", {"noSuchKey": 1}, "noSuchKey"),
    "a plugin's section in the group's file": ("group", {"plugins": {"git-workspace": {"noSuchKey": 1}}}, "noSuchKey"),
    "top level of the role's part": ("role", {"noSuchKey": 1}, "noSuchKey"),
    "a plugin's section in the role's part": ("role", {"plugins": {"permissions": {"noSuchKey": 1}}}, "noSuchKey"),
    "top level of settings.json": ("system", {"noSuchKey": 1}, "noSuchKey"),
    "an agent's section in settings.json": ("system", {"agents": {"claude": {"noSuchKey": 1}}}, "noSuchKey"),
    "a plugin's section in settings.json": ("system", {"plugins": {"github": {"noSuchKey": 1}}}, "noSuchKey"),
    # what GH-20 ignored until it was removed: now a key no owner declares
    "token-auth's resolveRole left in settings.json": ("system", {"plugins": {"token-auth": {"resolveRole": "r"}}}, "resolveRole"),
    # SET-23: the group's branchPrefix is the sandbox's own now, git-workspace declares none
    "git-workspace's branchPrefix left in the group's file": ("group", {"plugins": {"git-workspace": {"branchPrefix": "old"}}},
                                                              "branchPrefix"),
}


def put(configured, scope, setting):
    target = {"project": configured.projects["p"], "group": configured.groups["g"], "system": configured.system,
              "role": configured.roles["r"].setdefault("groupSettings", {}).setdefault("g", {})}[scope]
    for k, v in setting.items():
        if isinstance(v, dict):
            held = target.setdefault(k, {})
            for k2, v2 in v.items():
                held[k2] = {**held.get(k2, {}), **v2} if isinstance(v2, dict) else v2
        else:
            target[k] = v


@pytest.mark.parametrize("case", list(UNDECLARED))
def test_CFG_26_a_key_no_owner_declares_outside_the_project_file_refuses_it_naming_key_and_project_file(configured, case):
    """CFG-26: the group's file, the role's part in roles.json or settings.json setting a key no
    owner declares (top level, an agent's or a plugin's section; GH-20's retired resolveRole
    included): the run is refused, naming the key and the project file as where it belongs."""
    scope, setting, key = UNDECLARED[case]
    put(configured, scope, setting)
    done = configured.run("--project", "p", "--role", "r").refused()
    assert key in done.stderr and "project" in done.stderr.split(key, 1)[1], done.stderr


@pytest.mark.parametrize("setting", [
    {"noSuchKey": 1},
    {"agents": {"claude": {"noSuchKey": 1}}},
    {"plugins": {"git-workspace": {"noSuchKey": 1}}},
    {"plugins": {"no-such-plugin": {"x": 1}}},
], ids=["top-level", "agent-section", "plugin-section", "unknown-plugin"])
def test_CFG_27_a_key_no_owner_declares_in_the_project_file_does_not_refuse_it(configured, setting):
    """CFG-27: the project file setting a key no owner declares (top level, an agent's or a plugin's
    section): the run is not refused for it."""
    put(configured, "project", setting)
    configured.run("--project", "p", "--role", "r").ok()


# --- SET-13, SET-37, SET-17: the target branch -----------------------------------------------------

PROBE = """
import json, os
def register(api):
    api.on_start(lambda run: open(run.env["PROBE_LOG"], "a").write(json.dumps({"TARGET_BRANCH": run.env.get("TARGET_BRANCH")}) + "\\n"))
"""


def test_SET_13_SET_37_the_roles_target_branch_is_handed_every_stage_as_TARGET_BRANCH(configured, own_checkout, sb):
    """SET-13, SET-37: the role's targetBranch for the project's group: TARGET_BRANCH, in a plugin's
    host stage and in the sandbox."""
    own_checkout.plugin("probe", {"scope": "project"}, PROBE)
    configured.projects["p"]["plugins"] = {"probe": {"enabled": True}}
    configured.roles["r"] = {"groupSettings": {"g": {"targetBranch": "release/2"}, "other": {"targetBranch": "x"}}}
    log = sb.tmp / "probe.jsonl"
    done = configured.run("--project", "p", "--role", "r", command=own_checkout.command, PROBE_LOG=str(log)).ok()
    assert done.env.get("TARGET_BRANCH") == "release/2"
    assert [json.loads(line) for line in log.read_text().splitlines()] == [{"TARGET_BRANCH": "release/2"}]


@pytest.mark.parametrize("how", ["the role sets none", "the role sets one for another group",
                                 "the project's roleTargetBranch is false"])
def test_SET_13_SET_37_SET_17_on_the_repos_default_branch_no_TARGET_BRANCH_is_handed(configured, own_checkout, sb, how):
    """SET-13, SET-37, SET-17: where the run's target branch is the repo's default branch (the role
    sets none for the group, or the project turns the role's off), no stage gets TARGET_BRANCH."""
    own_checkout.plugin("probe", {"scope": "project"}, PROBE)
    configured.projects["p"]["plugins"] = {"probe": {"enabled": True}}
    if how == "the role sets one for another group":
        configured.roles["r"] = {"groupSettings": {"other": {"targetBranch": "x"}}}
    elif how == "the project's roleTargetBranch is false":
        configured.roles["r"] = {"groupSettings": {"g": {"targetBranch": "dev"}}}
        configured.projects["p"]["roleTargetBranch"] = False
    log = sb.tmp / "probe.jsonl"
    done = configured.run("--project", "p", "--role", "r", command=own_checkout.command, PROBE_LOG=str(log)).ok()
    assert "TARGET_BRANCH" not in done.env, done.env
    assert [json.loads(line) for line in log.read_text().splitlines()] == [{"TARGET_BRANCH": None}]


# --- SET-76 (with SET-13, SET-37, SET-17): a target branch the run is given ---------------------------

@pytest.mark.parametrize("how", ["the role sets one", "the role sets none", "the project's roleTargetBranch is false"])
def test_SET_76_SET_13_SET_37_SET_17_run_sh_target_is_the_runs_target_branch_handed_as_TARGET_BRANCH(
        configured, own_checkout, sb, how):
    """SET-76, SET-13, SET-37: `run.sh --target integration/x`: the run's target branch, in place of
    the role's targetBranch (dev) or where the role sets none; SET-17: whatever the project's
    roleTargetBranch says. Every stage (a plugin's host stage, the sandbox) gets TARGET_BRANCH
    integration/x."""
    own_checkout.plugin("probe", {"scope": "project"}, PROBE)
    configured.projects["p"]["plugins"] = {"probe": {"enabled": True}}
    if how != "the role sets none":
        configured.roles["r"] = {"groupSettings": {"g": {"targetBranch": "dev"}}}
    if how == "the project's roleTargetBranch is false":
        configured.projects["p"]["roleTargetBranch"] = False
    log = sb.tmp / "probe.jsonl"
    done = configured.run("--project", "p", "--role", "r", "--target", "integration/x", command=own_checkout.command,
                          PROBE_LOG=str(log)).ok()
    assert done.env.get("TARGET_BRANCH") == "integration/x", done.env
    assert [json.loads(line) for line in log.read_text().splitlines()] == [{"TARGET_BRANCH": "integration/x"}]

