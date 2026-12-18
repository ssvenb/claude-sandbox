"""Acceptance tests of the sandbox's own settings that issue #438 moved out of the plugins:
REQUIREMENTS.md › Configuration › Project file (CFG-04, CFG-28), Settings › Run branch (SET-23,
SET-78..SET-81) and Orchestrator (ORC-219, ORC-221).

Through a run as a session starts it (the driver interface's run, of a checkout of the test's own
with a `probe` plugin beside the shipped ones), on this machine's settings directory, against the
stand-in docker: what the run says, its exit status, the sandbox's environment (the container's
stage) and what the probe's host stage (on_start) saw of the core's variables."""
import datetime
import json

import pytest
from support.harness import REPO

SEEN = ("REPO_URL", "BRANCH_PREFIX", "RUN_BRANCH", "ORCHESTRATES", "RUN_ID")

PROBE = """
import json, os
SEEN = %r
def register(api):
    api.on_start(lambda run: open(run.env["PROBE_LOG"], "a").write(json.dumps({k: run.env.get(k) for k in SEEN}) + "\\n"))
""" % (SEEN,)

CLAUDE_PREFIX = json.loads((REPO / "agents/claude/agent.json").read_text())["git"]["branchPrefix"]


def today() -> set:
    """The UTC day now, and a moment ago (a run that began just before midnight)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    return {(now - datetime.timedelta(minutes=m)).strftime("%Y%m%d") for m in (0, 5)}


@pytest.fixture
def probed(configured, own_checkout, sb):
    """`probed.run(*args, scope=…)`: a run of the test's checkout with the probe switched on (in the
    project file, or in the group's file for `scope="group"`, as a group's run has no project file);
    `.seen` what the probe's host stage saw, one dict per run."""
    log = sb.tmp / "probe.jsonl"
    made = {}

    class Probed:
        @staticmethod
        def run(*args, scope="project", **env):
            if scope not in made:
                if made:
                    raise AssertionError("one probe per test")
                own_checkout.plugin("probe", {"scope": scope}, PROBE)
                made[scope] = True
            where = configured.projects["p"] if scope == "project" else configured.groups["g"]
            where.setdefault("plugins", {})["probe"] = {"enabled": True}
            return configured.run(*args, command=own_checkout.command, PROBE_LOG=str(log), **env)

        @staticmethod
        def seen() -> list:
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    Probed.configured = configured
    return Probed


# --- CFG-04, CFG-28: the project's repo, a setting of the sandbox's own -----------------------------

def test_CFG_04_the_project_files_repo_is_handed_every_stage_as_REPO_URL(probed):
    """CFG-04: the project file's top-level `repo` (no plugin's section): REPO_URL, in a plugin's host
    stage and in the sandbox."""
    probed.configured.projects["p"]["repo"] = "https://example.com/p.git"
    done = probed.run("--project", "p").ok()
    assert done.env.get("REPO_URL") == "https://example.com/p.git", done.env
    assert [s["REPO_URL"] for s in probed.seen()] == ["https://example.com/p.git"], probed.seen()


def test_CFG_04_a_repo_in_git_workspaces_section_is_no_repo(probed):
    """CFG-04: the repo comes from the project file's `repo` alone: `.plugins["git-workspace"].repo`
    (where the plugin kept it before) gives the run no repo."""
    probed.configured.projects["p"]["plugins"] = {"git-workspace": {"repo": "https://example.com/old.git"}}
    done = probed.run("--project", "p")
    assert "https://example.com/old.git" not in json.dumps(done.env), done.env
    assert not [s for s in probed.seen() if s.get("REPO_URL")], probed.seen()


def test_CFG_28_a_repo_without_git_workspace_switched_on_starts_the_run_and_clones_nothing(configured):
    """CFG-28 (with GW-01, PLG-05): a project naming a repo, git-workspace not switched on: the run
    starts, refused nothing, and git-workspace (which clones) does not run."""
    configured.projects["p"]["repo"] = "https://example.com/p.git"
    done = configured.run("--project", "p").ok()
    assert done.env.get("REPO_URL") == "https://example.com/p.git", done.env
    assert "git-workspace" not in done.plugins, done.plugins


# --- SET-23, SET-78, SET-80: the run's own branch, worked out on the host -----------------------------

def test_SET_23_SET_78_SET_80_the_groups_branchPrefix_begins_the_runs_own_branch_handed_every_stage(probed):
    """SET-23: the group's own `branchPrefix` (groups/g.json, no plugin's section): BRANCH_PREFIX;
    SET-78, SET-80: RUN_BRANCH team/<yyyymmdd>-<RUN_ID>, the run's creation day (UTC), in a plugin's
    host stage and in the sandbox."""
    probed.configured.groups["g"]["branchPrefix"] = "team"
    done = probed.run("--project", "p", "--run-id", "0a1b2c").ok()
    assert done.env.get("BRANCH_PREFIX") == "team", done.env
    assert done.env.get("RUN_BRANCH") in {f"team/{d}-0a1b2c" for d in today()}, done.env
    [seen] = probed.seen()
    assert seen["BRANCH_PREFIX"] == "team" and seen["RUN_BRANCH"] == done.env["RUN_BRANCH"], seen


def test_SET_23_SET_78_without_a_group_prefix_the_agent_manifests_branchPrefix_and_no_BRANCH_PREFIX(probed):
    """SET-23: the group sets no branchPrefix: the run's own branch begins with the agent manifest's
    (claude's claude-code), and no stage gets BRANCH_PREFIX (handed only where the group sets one)."""
    done = probed.run("--project", "p", "--run-id", "0a1b2d").ok()
    assert done.env.get("RUN_BRANCH") in {f"{CLAUDE_PREFIX}/{d}-0a1b2d" for d in today()}, done.env
    assert "BRANCH_PREFIX" not in done.env, done.env
    [seen] = probed.seen()
    assert seen["RUN_BRANCH"] == done.env["RUN_BRANCH"] and seen["BRANCH_PREFIX"] is None, seen


def test_SET_23_a_branchPrefix_in_git_workspaces_section_is_not_the_prefix(probed):
    """SET-23: the prefix is the group's own `branchPrefix`: `.plugins["git-workspace"].branchPrefix`
    (where the plugin kept it before) does not begin the run's branch."""
    probed.configured.groups["g"]["plugins"] = {"git-workspace": {"branchPrefix": "old"}}
    done = probed.run("--project", "p", "--run-id", "0a1b2e")
    assert not str(done.env.get("RUN_BRANCH", "")).startswith("old/"), done.env
    assert done.env.get("RUN_BRANCH") in {f"{CLAUDE_PREFIX}/{d}-0a1b2e" for d in today()}, done.said


def test_SET_23_without_any_prefix_the_agents_directory_name(machine_odd):
    """SET-23: neither the group nor the agent manifest (agent `odd`, of no `git.branchPrefix`) sets a
    prefix: the run's own branch begins with the agent's directory name."""
    done = machine_odd.run("--run-id", "0a1b2f").ok()
    env = dict(e.split("=", 1) for e in done.creates[-1]["Env"])
    assert env.get("RUN_BRANCH") in {f"odd/{d}-0a1b2f" for d in today()}, env


@pytest.fixture
def machine_odd(sb, short_tmp):
    from acceptance.test_agent_settings import Machine
    machine = Machine(sb, short_tmp)
    machine.own().agent("odd", {"name": "odd", "title": "Odd", "scope": "project", "section": "agents"},
                        "def register(api):\n    pass\n")
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": "odd"}
    return machine


def test_SET_78_SET_80_a_project_groups_run_has_its_own_branch_too(probed):
    """SET-78: a project group's run (`--group g`) gets its own branch name as a project's does:
    RUN_BRANCH lead/<yyyymmdd>-<RUN_ID> (SET-80), in a host stage and in the sandbox."""
    probed.configured.groups["g"]["branchPrefix"] = "lead"
    done = probed.run("--group", "g", "--run-id", "0a1b30", scope="group").ok()
    assert done.env.get("RUN_BRANCH") in {f"lead/{d}-0a1b30" for d in today()}, done.env
    assert [s["RUN_BRANCH"] for s in probed.seen()] == [done.env["RUN_BRANCH"]], probed.seen()


def test_SET_80_run_sh_branch_is_the_runs_branch_for_every_stage(probed):
    """SET-80: `--branch feature/x`: RUN_BRANCH feature/x, in a plugin's host stage too, not the run's
    own branch name."""
    probed.configured.groups["g"]["branchPrefix"] = "team"
    done = probed.run("--project", "p", "--run-id", "0a1b31", "--branch", "feature/x").ok()
    assert done.env.get("RUN_BRANCH") == "feature/x", done.env
    assert [s["RUN_BRANCH"] for s in probed.seen()] == ["feature/x"], probed.seen()


# --- SET-79, SET-81: a resumed run's branch ------------------------------------------------------------

def test_SET_79_a_resumed_run_keeps_the_branch_it_was_created_with_whatever_the_prefix_says_now(probed):
    """SET-79: run 0a1b32 created with the group's prefix `one`; the prefix changed to `two`; resumed,
    its branch is still one/<day it was created>-0a1b32, for every stage."""
    probed.configured.groups["g"]["branchPrefix"] = "one"
    first = probed.run("--project", "p", "--run-id", "0a1b32").ok()
    created = first.env.get("RUN_BRANCH")
    assert created in {f"one/{d}-0a1b32" for d in today()}, first.env
    probed.configured.groups["g"]["branchPrefix"] = "two"
    again = probed.run("--project", "p", "--resume", "0a1b32").ok()
    assert again.env.get("RUN_BRANCH") == created, again.env
    assert [s["RUN_BRANCH"] for s in probed.seen()] == [created, created], probed.seen()


def test_SET_79_SET_80_a_resumed_run_given_branch_works_on_that_branch(probed):
    """SET-80 (with SET-79): a resumed run given `--branch fix/y`: RUN_BRANCH fix/y."""
    probed.run("--project", "p", "--run-id", "0a1b33").ok()
    again = probed.run("--project", "p", "--resume", "0a1b33", "--branch", "fix/y").ok()
    assert again.env.get("RUN_BRANCH") == "fix/y", again.env
    assert probed.seen()[-1]["RUN_BRANCH"] == "fix/y", probed.seen()


def test_SET_81_resuming_a_run_that_kept_no_branch_is_refused_before_its_container(configured):
    """SET-81: `--resume 0a1b34`, a run that kept no own branch name (nothing was kept with it on this
    machine): an error message saying it was created before runs kept their branch and cannot be
    resumed, exit status 1, no container."""
    done = configured.run("--project", "p", "--resume", "0a1b34").refused()
    said = done.stderr.lower()
    assert "branch" in said and "cannot be resumed" in said, done.stderr


# --- ORC-219, ORC-221: whether a role orchestrates a project group --------------------------------------

def test_ORC_219_a_role_that_orchestrates_the_group_hands_every_stage_ORCHESTRATES_1(probed):
    """ORC-219: role r's `groupSettings.g.orchestrates` true: the group's run as r hands its host
    stages and the sandbox ORCHESTRATES=1."""
    probed.configured.roles["r"] = {"groupSettings": {"g": {"orchestrates": True}}}
    done = probed.run("--group", "g", "--role", "r", scope="group").ok()
    assert done.env.get("ORCHESTRATES") == "1", done.env
    assert [s["ORCHESTRATES"] for s in probed.seen()] == ["1"], probed.seen()


def orchestrating_h(probed, g_settings: dict):
    """Groups g and h; role r orchestrates h, and for g has `g_settings`: the group's runs of g and of
    h as r, done (h's the control: it does get ORCHESTRATES=1)."""
    probed.configured.system["groups"] = ["g", "h"]
    probed.configured.groups["h"] = {"agentProfile": "p", "plugins": {"probe": {"enabled": True}}}
    probed.configured.roles["r"] = {"groupSettings": {"g": g_settings, "h": {"orchestrates": True}}}
    on_g = probed.run("--group", "g", "--role", "r", scope="group")
    on_h = probed.run("--group", "h", "--role", "r", scope="group")
    return on_g, on_h


@pytest.mark.parametrize("how", ["false", "unset"])
def test_ORC_219_a_role_that_does_not_orchestrate_the_group_hands_no_ORCHESTRATES(probed, how):
    """ORC-219: r's `orchestrates` for g false or unset (true for group h): g's run gets no
    ORCHESTRATES in any stage, h's ORCHESTRATES=1."""
    on_g, on_h = orchestrating_h(probed, {"orchestrates": False} if how == "false" else {})
    on_g.ok()
    assert "ORCHESTRATES" not in on_g.env, on_g.env
    assert on_h.ok().env.get("ORCHESTRATES") == "1", on_h.env
    assert [s["ORCHESTRATES"] for s in probed.seen()] == [None, "1"], probed.seen()


def test_ORC_219_orchestrator_plugins_switch_alone_makes_no_orchestrator(probed):
    """ORC-219: the orchestrator plugin switched on for r and g, no `orchestrates` for g (r orchestrates
    group h): g's run gets no ORCHESTRATES (the switch is the plugin's, not whether the role
    orchestrates); h's does."""
    on_g, on_h = orchestrating_h(probed, {"plugins": {"orchestrator": {"enabled": True}}})
    assert "ORCHESTRATES" not in on_g.env, on_g.env
    assert on_h.ok().env.get("ORCHESTRATES") == "1", on_h.env
    assert probed.seen() and probed.seen()[0]["ORCHESTRATES"] is None, probed.seen()


def test_ORC_221_a_role_orchestrating_without_the_orchestrator_plugin_runs_the_groups_run_refusing_nothing(configured):
    """ORC-221 (ORC-50): role r orchestrates g, the orchestrator plugin not switched on: the group's run
    starts (ORCHESTRATES=1, no repo), refused nothing, and the orchestrator plugin does not run."""
    configured.roles["r"] = {"groupSettings": {"g": {"orchestrates": True}}}
    done = configured.run("--group", "g", "--role", "r").ok()
    assert done.env.get("ORCHESTRATES") == "1", done.env
    assert "orchestrator" not in done.plugins and not done.env.get("REPO_URL"), done.env
