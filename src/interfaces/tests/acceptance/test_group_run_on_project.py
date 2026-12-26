"""Acceptance tests of a project group's run started on one of the group's projects: REQUIREMENTS.md ›
Plugins › orchestrator (ORC-50..ORC-52, ORC-231..ORC-239), Configuration › Project file
(CFG-22, CFG-24) and the image's tag (INST-33).

Through a run as a session starts it (the driver interface's run, which run.sh's session runs, of a
checkout of the test's own where a plugin of the test's is needed), on this machine's settings
directory, against the stand-in docker: what the run says, its exit status, the sandbox it starts (its
environment, the image's build args and tag) and what a forge provider of the test's own was asked."""
import hashlib
import json
import re

import pytest

REPO_P = "https://example.com/o/p.git"
REPO_Q = "https://example.com/o/q.git"

# A provider plugin of the test's own (PLG-56): it provides forge.create-branch, records each call
# (its argument, and how many agents' containers, `sandbox-<RUN_ID>`, the stand-in docker had created by then) in CALLS, and
# answers what ANSWER holds: {"raise": message} raises, anything else is its answer.
FORGER = """
import json, os
CALLS, ANSWER, DOCKER = {calls!r}, {answer!r}, {docker!r}

def created():
    try:
        return sum(1 for line in open(DOCKER) if json.loads(line)[0] == "create" and json.loads(line)[1].startswith("sandbox-"))
    except OSError:
        return 0

def create_branch(view, arg):
    if isinstance(arg, str):
        arg = json.loads(arg)
    with open(CALLS, "a") as f:
        f.write(json.dumps({{"arg": arg, "containers_before": created()}}) + "\\n")
    try:
        said = json.load(open(ANSWER))
    except (OSError, ValueError):
        said = {{"created": True, "message": "made it"}}
    if isinstance(said, dict) and "raise" in said:
        raise RuntimeError(said["raise"])
    return said

def register(api):
    api.provide("forge.create-branch", create_branch)
"""
# What the forger's manifest declares of the operation it provides (PLG-56, PLG-68: the sandbox declares none).
OPERATIONS = {"forge.create-branch": {"takes": {"name": "string"}, "answers": {"created": "boolean", "message": "string"}}}


@pytest.fixture
def lead(configured):
    """Group g of projects p (repo REPO_P, a permissions tool and project-setup's tools of its own,
    git-workspace on) and q (repo REPO_Q); group h of project x; role r orchestrates g (ORC-222),
    role coder does not."""
    configured.system["groups"] = ["g", "h"]
    configured.groups["h"] = {"agentProfile": "p"}
    configured.roles = {"r": {"groupSettings": {"g": {"orchestrates": True}}}, "coder": {}}
    configured.projects = {
        "p": {"group": "g", "repo": REPO_P, "plugins": {
            "git-workspace": {"enabled": True},
            "permissions": {"tools": ["apt"]},
            "project-setup": {"tools": ["ruff"]}}},
        "q": {"group": "g", "repo": REPO_Q, "plugins": {"git-workspace": {"enabled": True}}},
        "x": {"group": "h", "repo": "https://example.com/o/x.git"},
    }
    return configured


@pytest.fixture
def forge(lead, own_checkout, sb):
    """The forge provider `forger` in the test's checkout, enabled for p and q (its `scope` the
    project's); `.calls()` what it was asked; `.answer(a)` what it answers next; `.run(*args)` a run
    of that checkout."""
    calls, answer = sb.tmp / "forge-calls.jsonl", sb.tmp / "forge-answer.json"
    own_checkout.plugin("forger", {"scope": "project", "priority": 90, "operations": OPERATIONS},
                        FORGER.format(calls=str(calls), answer=str(answer), docker=str(sb.tmp / "fake-docker/calls.jsonl")))
    for name in ("p", "q"):
        lead.projects[name]["plugins"]["forger"] = {"enabled": True}

    class Forge:
        @staticmethod
        def calls() -> list:
            return [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []

        @staticmethod
        def answer(said) -> None:
            answer.write_text(json.dumps(said))

        @staticmethod
        def run(*args, **env):
            return lead.run(*args, command=own_checkout.command, **env)
    return Forge


def on_p(*more):
    return ("--group", "g", "--role", "r", "--project", "p", *more)


def expected_tag(agent: str, name: str, group: bool = False) -> str:
    """INST-33's tag, worked out from its text."""
    kind = "group" if group else "project"
    digest = hashlib.sha256(f"{agent}:{kind}:{name}".encode()).hexdigest()[:12]
    part = re.sub(r"[^A-Za-z0-9_.-]", "-", f"{agent}-group-{name}" if group else f"{agent}-{name}")
    return f"claude-agent:{part[:128 - len('-' + digest)]}-{digest}"


def tags(done) -> list:
    return [c[c.index("--tag") + 1] for c in done.calls if c[0] == "build" and "--tag" in c]


# --- ORC-51, CFG-24, CFG-22: run.sh --group --role --project ---------------------------------------

def test_ORC_51_CFG_24_group_role_and_project_of_an_orchestrating_role_start_the_groups_run(lead):
    """ORC-51, CFG-24: `--group g --role r --project p`, r orchestrating g: not refused; the project
    group's run of g as r starts (ORCHESTRATES=1, ORC-222; the group's run said)."""
    done = lead.run(*on_p("--run-id", "0c0001"))
    assert done.returncode == 0, f"ORC-51: the group's run on p was refused (exit {done.returncode}):\n{done.stderr}"
    assert done.env.get("ORCHESTRATES") == "1", done.env
    assert "🗂️  Project group: g" in done.stdout, done.stdout


def test_CFG_24_project_and_group_with_no_role_stop_the_run(lead):
    """CFG-24: `--project p --group g` and no `--role`: an error message and exit status 1, no container."""
    done = lead.run("--project", "p", "--group", "g").refused()
    assert done.stderr.strip()


def test_CFG_24_project_and_group_with_a_role_that_does_not_orchestrate_the_group_stop_the_run(lead):
    """CFG-24: `--project p --group g --role coder`, coder not orchestrating g: an error message and
    exit status 1, no container (while r, which orchestrates g, starts: ORC-51)."""
    done = lead.run("--project", "p", "--group", "g", "--role", "coder").refused()
    assert done.stderr.strip()
    assert lead.run(*on_p("--run-id", "0c0002")).returncode == 0, "ORC-51: the orchestrating role's run on p was refused too"


def test_CFG_22_ORC_52_group_without_project_is_still_the_groups_own_run_with_no_project_file(lead):
    """CFG-22, ORC-52: `--group g --role r` without --project: the group's own run, no project file, no
    repo, none of p's settings (its permissions tool, project-setup's tools), git-workspace not run."""
    done = lead.run("--group", "g", "--role", "r").ok()
    assert "📄 Project config: " not in done.stdout, done.stdout
    assert not done.env.get("REPO_URL") and "PERMISSIONS_TOOLS" not in done.env, done.env
    assert "git-workspace" not in done.plugins, done.plugins


# --- ORC-231, ORC-50, ORC-232: the run on the project ---------------------------------------------

def test_ORC_231_ORC_50_the_groups_run_on_p_gets_ps_repo_its_branch_and_ps_settings(lead):
    """ORC-231, ORC-50: `--group g --role r --project p --branch feature/a`: the run has p's repo
    (REPO_URL, git-workspace runs to clone it into /workspace), works on feature/a (RUN_BRANCH), and is
    configured as r's run on p: p's file read (its permissions tool, project-setup's tools)."""
    done = lead.run(*on_p("--branch", "feature/a", "--run-id", "0c0003"))
    assert done.returncode == 0, f"the group's run on p was refused (exit {done.returncode}):\n{done.stderr}"
    assert done.env.get("REPO_URL") == REPO_P, done.env
    assert done.env.get("RUN_BRANCH") == "feature/a", done.env
    assert "git-workspace" in done.plugins, done.plugins
    assert done.env.get("PERMISSIONS_TOOLS") == "apt", done.env          # p's file: permissions
    assert done.build_args.get("BUILD_TOOLS") == "ruff", done.build_args  # p's file: project-setup's tools


def test_ORC_232_the_groups_run_on_p_stays_the_orchestrator_of_the_group(lead):
    """ORC-232: started on p, the run is still g's run of r: an orchestrator (ORCHESTRATES=1), the
    project group g said as its group."""
    done = lead.run(*on_p("--run-id", "0c0004"))
    assert done.returncode == 0, f"the group's run on p was refused (exit {done.returncode}):\n{done.stderr}"
    assert done.env.get("ORCHESTRATES") == "1", done.env
    assert "🗂️  Project group: g" in done.stdout, done.stdout


# --- INST-33: the image's tag ---------------------------------------------------------------------

def test_INST_33_the_groups_run_on_a_project_is_tagged_as_the_projects_image(lead):
    """INST-33: a project group's run started on p is no run "on no project": its image is tagged
    claude-agent:claude-p-<hash of claude:project:p>, not the group's tag."""
    done = lead.run(*on_p("--run-id", "0c0005"))
    assert done.returncode == 0, f"the group's run on p was refused (exit {done.returncode}):\n{done.stderr}"
    assert tags(done) == [expected_tag("claude", "p")], tags(done)


def test_INST_33_the_groups_run_on_no_project_keeps_the_groups_tag(lead):
    """INST-33: `--group g --role r`, no project: claude-agent:claude-group-g-<hash>."""
    done = lead.run("--group", "g", "--role", "r").ok()
    assert tags(done) == [expected_tag("claude", "g", group=True)], tags(done)


# --- ORC-233, ORC-234, ORC-239: what run.sh refuses --------------------------------------

def test_ORC_233_a_project_of_another_group_stops_the_run_naming_the_groups_projects(lead):
    """ORC-233: `--group g --role r --project x`, x a project of group h: an error naming g's projects
    (p and q), exit status 1, no container."""
    done = lead.run("--group", "g", "--role", "r", "--project", "x").refused()
    words = set(re.findall(r"[\w.-]+", done.stderr))
    assert {"p", "q"} <= words, f"ORC-233: g's projects p and q not named:\n{done.stderr}"


def test_ORC_234_group_with_branch_and_no_project_stops_the_run(lead):
    """ORC-234: `--group g --role r --branch feature/a` without --project: an error saying a branch
    needs a project (--project), exit status 1, no container."""
    done = lead.run("--group", "g", "--role", "r", "--branch", "feature/a").refused()
    said = [line for line in done.stderr.splitlines() if not line.startswith("Usage:")]
    assert [line for line in said if "--project" in line and "branch" in line.lower()], done.stderr


@pytest.mark.parametrize("project", [False, True], ids=["no-project", "on-p"])
def test_ORC_239_group_with_base_stops_the_run(lead, project):
    """ORC-239: `--group g --role r [--project p] --base dev`: an error saying an orchestrator's branch
    is cut from the repo's default branch, exit status 1, no container."""
    args = on_p() if project else ("--group", "g", "--role", "r")
    done = lead.run(*args, "--base", "dev").refused()
    assert "default branch" in done.stderr.lower(), done.stderr


# --- ORC-235: resuming ----------------------------------------------------------------------------

@pytest.mark.parametrize("given", [(), ("--project", "q", "--branch", "other/b")], ids=["as-is", "other-project-and-branch"])
def test_ORC_235_a_resumed_group_run_on_p_resumes_on_p_and_its_branch(lead, given):
    """ORC-235: g's run on p on feature/r resumed (with no --project and --branch, or with q's and
    another branch): on p (p's repo) and on feature/r, as kept with the run."""
    first = lead.run(*on_p("--branch", "feature/r", "--run-id", "0c0006"))
    assert first.returncode == 0, f"the group's run on p was refused (exit {first.returncode}):\n{first.stderr}"
    again = lead.run("--group", "g", "--role", "r", "--resume", "0c0006", *given)
    assert again.returncode == 0, f"exit {again.returncode}:\n{again.stderr}"
    assert again.env.get("REPO_URL") == REPO_P, again.env
    assert again.env.get("RUN_BRANCH") == "feature/r", again.env


# --- ORC-236, ORC-237, ORC-238: the branch made on the forge ---------------------------------------

def test_ORC_236_the_runs_branch_is_created_on_the_forge_before_the_container(forge):
    """ORC-236: g's run on p on feature/f: forge.create-branch asked on p with name feature/f, before
    the run's container was created."""
    done = forge.run(*on_p("--branch", "feature/f", "--run-id", "0c0007"))
    assert done.returncode == 0, f"exit {done.returncode}:\n{done.stderr}"
    asked = forge.calls()
    assert [c["arg"].get("name") for c in asked] == ["feature/f"], asked
    assert asked[0]["containers_before"] == 0, asked


def test_ORC_236_the_runs_own_branch_is_created_too_and_again_on_resume(forge):
    """ORC-236: g's run on p with no --branch: forge.create-branch with its own branch (RUN_BRANCH);
    resumed: asked again with the same name, before that container."""
    done = forge.run(*on_p("--run-id", "0c0008"))
    assert done.returncode == 0, f"exit {done.returncode}:\n{done.stderr}"
    branch = done.env.get("RUN_BRANCH")
    assert branch and [c["arg"].get("name") for c in forge.calls()] == [branch], (branch, forge.calls())
    again = forge.run("--group", "g", "--role", "r", "--resume", "0c0008")
    assert again.returncode == 0, f"exit {again.returncode}:\n{again.stderr}"
    asked = forge.calls()
    assert [c["arg"].get("name") for c in asked] == [branch, branch], asked
    assert asked[1]["containers_before"] == 0, asked  # each run starts on a fresh stand-in docker (Configured.run)


def test_ORC_237_a_failing_provider_stops_the_run_with_its_message_in_one_line(forge):
    """ORC-237 (PLG-62): the provider raises "forge said no" / "on two lines": the run stops before its
    container (exit status 1) with the message in one line."""
    forge.answer({"raise": "forge said no\non two lines"})
    done = forge.run(*on_p("--branch", "feature/g", "--run-id", "0c0009")).refused()
    assert forge.calls(), "ORC-236: forge.create-branch was not asked"
    assert [line for line in done.said.splitlines() if "forge said no" in line and "on two lines" in line], done.said


def test_ORC_237_a_provider_answer_lacking_a_field_stops_the_run(forge):
    """ORC-237 (PLG-61): the provider answers without `created`: the run stops before its container,
    exit status 1, saying forge.create-branch failed."""
    forge.answer({"message": "no created field"})
    done = forge.run(*on_p("--branch", "feature/h", "--run-id", "0c000a")).refused()
    assert forge.calls(), "ORC-236: forge.create-branch was not asked"
    assert "created" in done.said, done.said


def test_ORC_237_two_providers_stop_the_run_with_the_configuration_error(forge, lead, own_checkout, sb):
    """ORC-237 (PLG-60): two plugins enabled for p provide forge.create-branch: the run stops before its
    container, exit status 1, the configuration error naming both, in one line."""
    own_checkout.plugin("smith", {"scope": "project", "priority": 91, "operations": OPERATIONS},
                        FORGER.format(calls=str(sb.tmp / "smith-calls.jsonl"), answer=str(sb.tmp / "none.json"),
                                      docker=str(sb.tmp / "fake-docker/calls.jsonl")))
    lead.projects["p"]["plugins"]["smith"] = {"enabled": True}
    done = forge.run(*on_p("--branch", "feature/i", "--run-id", "0c000b")).refused()
    assert [line for line in done.said.splitlines() if "forger" in line and "smith" in line], done.said


def test_ORC_238_no_provider_goes_on_without_asking(lead):
    """ORC-238 (PLG-59): no plugin enabled for p provides forge.create-branch: g's run on p starts as
    though nothing were asked, on its branch, git-workspace cutting it."""
    done = lead.run(*on_p("--branch", "feature/j", "--run-id", "0c000c"))
    assert done.returncode == 0, f"exit {done.returncode}:\n{done.stderr}"
    assert done.env.get("RUN_BRANCH") == "feature/j" and done.env.get("REPO_URL") == REPO_P, done.env
    assert "git-workspace" in done.plugins, done.plugins
