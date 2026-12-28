"""Acceptance tests of REQUIREMENTS.md's Configuration › Project file (CFG-01..03, CFG-08,
CFG-18..23, CFG-26, CFG-27), Settings › Target branch (SET-13, SET-37) and Settings › Environment (SET-31):
a run as a session starts it (the driver interface's run, which run.sh's session runs), on what was
entered, against the stand-in docker; what it says, its exit status, and the
sandbox it starts (its environment, the image's build args). What a save refuses, a run never sees: its message is looked at then (`refusal`)."""
import json

import pytest

from support.standins import ANOTHER_PLUGIN, AN_AGENT, A_PLUGIN

from acceptance.interfaces_fixtures import BY_SETTINGS, refusal

PROJECT_LINE = "📄 Project config: "


def used_project(done) -> str:
    """The project's file that the run says it goes by, by its name (CFG-01)."""
    lines = [line[len(PROJECT_LINE):].strip() for line in done.stdout.splitlines() if line.startswith(PROJECT_LINE)]
    assert lines, f"no project file said:\n{done.said}"
    return lines[-1].rpartition("/")[2].removesuffix(".json")


# --- SET-31, CFG-01: what is kept, and nothing the environment names ------------------------------------------------

THEIRS = {"BY_SETTINGS_TOOLS": "npm", "TARGET_BRANCH": "theirs"}


def of_the_starters(configured, folder) -> dict:
    """Settings of the same names that say otherwise, in the shape of a settings directory, in `folder`."""
    (folder / "groups").mkdir(parents=True, exist_ok=True)
    (folder / "projects").mkdir(exist_ok=True)
    (folder / "projects/p.json").write_text(json.dumps({"group": "g", "plugins": {BY_SETTINGS: {"tools": ["npm"]}}}))
    (folder / "roles.json").write_text(json.dumps({"r": {"groupSettings": {"g": {"targetBranch": "theirs"}}}}))
    (folder / "settings.json").write_text(json.dumps({**configured.system, "groups": ["g", "theirs"]}))
    (folder / "groups/g.json").write_text(json.dumps(configured.groups["g"]))
    (folder / "auth.json").write_text(json.dumps({"tok": {"type": "an-agent-token", "token": "theirs"}}))
    (folder / "auth.json").chmod(0o600)
    return folder


@pytest.mark.parametrize("name, what", [("SANDBOX_SETTINGS_DIR", "."), ("XDG_CONFIG_HOME", ".."), ("PROJECT_CONFIG_FILE", "projects/p.json"), ("SANDBOX_PROJECTS_DIR", "projects"),
                                        ("SANDBOX_AUTH_FILE", "auth.json"), ("SANDBOX_SETTINGS_FILE", "settings.json"), ("SANDBOX_ROLES_FILE", "roles.json"), ("SANDBOX_GROUPS_DIR", "groups"), (None, None)])
def test_SET_31_CFG_01_a_run_goes_by_what_is_kept_and_by_no_file_that_its_starters_environment_names(configured, sb, name, what):
    """SET-31, CFG-01, USR-01: once all is entered, the directory ~/.config/claude-sandbox and the file or directory that a variable of the starter's names (each that named one before among them)
    say otherwise: the run has the project's settings, the role's target branch and the group's profile that were entered."""
    configured.projects["p"]["plugins"] = {BY_SETTINGS: {"tools": ["apt"]}}
    configured.roles["r"] = {"groupSettings": {"g": {"targetBranch": "dev"}}}

    def after():
        of_the_starters(configured, configured.dir)
        of_the_starters(configured, sb.tmp / "theirs/claude-sandbox")
    env = {name: str((sb.tmp / "theirs/claude-sandbox" / what).resolve())} if name else {}
    done = configured.run("--project", "p", "--role", "r", after=after, **env).ok()
    assert used_project(done) == "p"
    assert {k: done.env.get(k) for k in THEIRS} == {"BY_SETTINGS_TOOLS": "apt", "TARGET_BRANCH": "dev"}, f"SET-31: {name}: {done.env}"
    assert "👤 Agent profile: an-agent p" in done.stdout and "🔐 Authentication: tok" in done.stdout


# --- CFG-02: nowhere else -------------------------------------------------------------------------

LEAKED = {"BY_SETTINGS_STRICT": "1", "A_PLUGIN_COMMAND": "of-the-env", "REPO_URL": "https://example.com/env.git", "TARGET_BRANCH": "from-env", "BRANCH_PREFIX": "from-env",
          "A_PLUGIN_ROLE_NOTE": "from-env"}


def test_CFG_02_a_variable_of_the_environment_named_like_a_setting_sets_nothing(configured):
    """CFG-02: the variables settings are read from (plugins' BY_SETTINGS_STRICT and A_PLUGIN_COMMAND, the
    sandbox's own REPO_URL, the target branch, …) set in the environment: no plugin runs for them,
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
    """CFG-02 (with AUTH-08): `--set BY_SETTINGS_STRICT=1`, a setting's variable, is that run's setting."""
    configured.projects["p"]["plugins"] = {BY_SETTINGS: {"tools": ["apt"]}}
    done = configured.run("--project", "p", "--set", "BY_SETTINGS_STRICT=1").ok()
    assert done.env.get("BY_SETTINGS_STRICT") == "1", done.env


# --- CFG-03, CFG-21: --project ---------------------------------------------------------------------

def test_CFG_03_project_starts_the_run_with_that_projects_file(configured):
    """CFG-03: of two projects, `--project p` has p's settings and `--project q` has q's."""
    configured.projects["p"]["plugins"] = {BY_SETTINGS: {"tools": ["apt"]}}
    configured.projects["q"] = {"group": "g", "plugins": {BY_SETTINGS: {"tools": ["npm"]}}}
    for name, tools in (("p", "apt"), ("q", "npm")):
        done = configured.run("--project", name).ok()
        assert used_project(done) == name and done.env.get("BY_SETTINGS_TOOLS") == tools, f"CFG-03: {name}: {done.env}"


@pytest.mark.parametrize("where", ["a project's checkout", "elsewhere"])
def test_CFG_20_a_run_of_neither_a_project_nor_a_project_group_is_refused(configured, sb, where):
    """CFG-20: neither --project nor --group: an error message and exit status 1, whatever directory it was started in, also one with a project's checkout, and whatever PROJECT_CONFIG_FILE says."""
    folder = sb.cwd if where == "a project's checkout" else sb.home
    file = sb.tmp / "mine.json"
    file.write_text(json.dumps({"group": "g"}))
    for env in ({}, {"PROJECT_CONFIG_FILE": str(file)}):
        done = configured.run(cwd=folder, **env).refused()
        assert "project" in done.stderr, f"CFG-20: {done.stderr}"


@pytest.mark.parametrize("name", ["nope", "a/b", ".hidden", "..", ""])
def test_CFG_21_a_project_with_no_file_stops_the_run_naming_the_file(configured, name):
    """CFG-21: no projects/<name>.json (or a name that is empty, holds a / or starts with a .): an
    error message naming the file, projects/<name>.json, and exit status 1."""
    done = configured.run("--project", name).refused()
    assert f"{name}.json" in done.stderr, done.stderr


@pytest.mark.parametrize("project", [{}, {"group": "nosuch"}], ids=["none", "one there is not"])
def test_CFG_19_a_project_whose_file_names_no_group_there_is_is_refused(configured, project):
    """CFG-19: a project's file without a `group`, or with one that is not among the system's: refused, naming the key."""
    configured.projects["p"] = project
    assert "group" in refusal(configured, "--project", "p")


# --- CFG-22, CFG-23: --group ---------------------------------------------------------------

def test_CFG_22_group_starts_the_groups_own_run_with_no_project_file(configured):
    """CFG-22: `--group g`, which has a project with a repo: the
    group's run, no project file read, no repo (CFG-04: the project file's `repo`), and a plugin
    that only the project's file switches on does not run."""
    configured.projects["p"]["repo"] = "https://example.com/p.git"  # CFG-04: the project file's own
    configured.projects["p"]["plugins"] = {BY_SETTINGS: {"tools": ["apt"]}}
    done = configured.run("--group", "g").ok()
    assert "🗂️  Project group: g" in done.stdout, done.stdout
    assert PROJECT_LINE not in done.stdout
    assert not done.env.get("REPO_URL") and "BY_SETTINGS_TOOLS" not in done.env, done.env
    assert BY_SETTINGS not in done.plugins


def test_CFG_23_a_group_that_is_not_one_of_the_systems_stops_the_run_naming_the_groups_there(configured):
    """CFG-23: an error message naming the system's groups, and exit status 1."""
    configured.system["groups"] = ["g", "second-group"]
    done = configured.run("--group", "nope").refused()
    assert "nope" in done.stderr and "g" in done.stderr and "second-group" in done.stderr, done.stderr


# --- CFG-08: the repo -----------------------------------------------------------------------------

@pytest.mark.parametrize("repo", ["/home/me/repo", "./repo", "repo", "../repo.git", "~/src/repo", 5, ["https://x/r.git"]])
def test_CFG_08_a_repo_that_is_neither_none_nor_a_git_url_is_refused(configured, repo):
    """CFG-08: a path on this machine (or anything else that is no git URL) as the project file's
    `repo` (CFG-04) is refused."""
    configured.projects["p"]["repo"] = repo
    assert "repo" in refusal(configured, "--project", "p")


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
    "agent in the project file": ("project", {"agent": AN_AGENT}, "agent", "group"),
    "agentVersion in the project file": ("project", {"agentVersion": "1.2.3"}, "agentVersion", "profile"),
    "a role's targetBranch in the group's file": ("group", {"targetBranch": "dev"}, "targetBranch", "role"),
    "a project's repo in the role's part": ("role", {"repo": "https://x/r.git"}, "repo", "project"),  # CFG-04: the sandbox's own
    "a group's branchPrefix in the project file": ("project", {"branchPrefix": "x"}, "branchPrefix", "group"),  # SET-23
    "a role's orchestrates in the group's file": ("group", {"orchestrates": True}, "orchestrates", "role"),
    "a group's agentProfile in settings.json": ("system", {"agentProfile": "p"}, "agentProfile", "group"),
    "a group's setting of a plugin in the project file": ("project", {"plugins": {A_PLUGIN: {"groupNote": "x"}}}, "groupNote", "group"),
    "a profile's auth outside a profile in settings.json": ("system", {"agents": {AN_AGENT: {"auth": "tok"}}}, "auth", "profile"),
}


@pytest.mark.parametrize("case", list(CASES))
def test_CFG_18_a_setting_in_another_file_than_its_owner_declares_refuses_the_file_naming_key_and_file(configured, case):
    """CFG-18: a file of the run's configuration setting what its owner declares for another (or a
    profile setting outside a profile): the file is refused, naming the key and the file it belongs in."""
    scope, setting, key, belongs = CASES[case]
    target = {"project": configured.projects["p"], "group": configured.groups["g"], "system": configured.system,
              "role": configured.roles["r"].setdefault("groupSettings", {}).setdefault("g", {})}[scope]
    for k, v in setting.items():
        target[k] = {**target.get(k, {}), **v} if isinstance(v, dict) else v
    said = refusal(configured, "--project", "p", "--role", "r")
    assert key in said and belongs in said.split(key, 1)[1], said


# --- CFG-26, CFG-27: keys no owner declares ------------------------------------------------------

UNDECLARED = {
    # file: (where the key is put, the setting, the undeclared key)
    "top level of the group's file": ("group", {"noSuchKey": 1}, "noSuchKey"),
    "a plugin's section in the group's file": ("group", {"plugins": {A_PLUGIN: {"noSuchKey": 1}}}, "noSuchKey"),
    "top level of the role's part": ("role", {"noSuchKey": 1}, "noSuchKey"),
    "a plugin's section in the role's part": ("role", {"plugins": {BY_SETTINGS: {"noSuchKey": 1}}}, "noSuchKey"),
    "top level of settings.json": ("system", {"noSuchKey": 1}, "noSuchKey"),
    "an agent's section in settings.json": ("system", {"agents": {AN_AGENT: {"noSuchKey": 1}}}, "noSuchKey"),
    "a plugin's section in settings.json": ("system", {"plugins": {ANOTHER_PLUGIN: {"noSuchKey": 1}}}, "noSuchKey"),
    # SET-23: the group's branchPrefix is the sandbox's own, no plugin declares one
    "a branchPrefix left in a plugin's section of the group's file": ("group", {"plugins": {A_PLUGIN: {"branchPrefix": "old"}}}, "branchPrefix"),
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
    owner declares (top level, an agent's or a plugin's section): the file is refused, naming the key and the project file as where it belongs."""
    scope, setting, key = UNDECLARED[case]
    put(configured, scope, setting)
    said = refusal(configured, "--project", "p", "--role", "r")
    assert key in said and "project" in said.split(key, 1)[1], said


@pytest.mark.parametrize("setting", [
    {"noSuchKey": 1},
    {"agents": {AN_AGENT: {"noSuchKey": 1}}},
    {"plugins": {A_PLUGIN: {"noSuchKey": 1}}},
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
    configured.system["groups"] = ["g", "other"]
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
        configured.system["groups"] = ["g", "other"]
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
