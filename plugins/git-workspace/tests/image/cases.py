"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
import json
import os
import subprocess
import time

import pytest
from support.harness import REPO
from support.image import AGENT, PREFIX, TERMINAL, boot, run_args

GIT_PROBE = ("cd /workspace; git rev-parse --abbrev-ref HEAD; git config user.name; git config user.email; "
             "git log -1 --format=%s; stat -c %U .")


def test_its_hook_is_executable_in_the_image(image):
    assert boot(image, probe="[ -x /opt/plugins/git-workspace/bin/hooks/pre-push ] || echo hook not executable").out == ""


def test_git_workspace_creates_the_runs_branch(image):
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git", BASE_BRANCH="main", BRANCH_GUARD="1")
    branch = f"{PREFIX}/20260102-abc123"
    name = json.loads((REPO / "agents" / AGENT / "agent.json").read_text())["git"]["name"]
    assert b.out.splitlines() == [branch, name, f"{AGENT}@sandbox.local", "initial", "node"]
    assert (b.env["AGENT_BRANCH"], b.env["AGENT_BRANCH_PREFIX"]) == (branch, PREFIX)
    assert f"on the branch {branch}, created for this sandbox run (RUN_ID=abc123) off main" in b.briefing
    assert "Only this branch can be pushed: a pre-push hook rejects any other ref." in b.briefing


def test_without_a_repo_the_run_gets_an_empty_one_of_its_own(image):
    b = boot(image, "git-workspace", "cd /workspace; git symbolic-ref --short HEAD; git remote; git config user.email; stat -c %U .",
             BRANCH_GUARD="1")
    assert b.out.splitlines() == [f"{PREFIX}/20260102-abc123", f"{AGENT}@sandbox.local", "node"]
    assert "a new git repository at /workspace, with no remote" in b.briefing
    assert "allows pushes" not in b.briefing


def test_the_web_server_lists_a_running_runs_changes_as_its_agent_user(image, on_the_service):
    """changes.py from the host, as the run's executor runs it (WEB_RUN_ID, the plugin's token of the run): into
    the run's container, through the sandbox service, as the agent. The entrypoint renumbers node to the host user's uid, which `docker exec -u node`
    misses: git there would refuse the checkout as someone else's and find no repository."""
    if not TERMINAL:
        pytest.skip(f"{AGENT} runs only as a web chat")
    run_id = os.urandom(3).hex()
    name = f"sandbox-{run_id}"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--label", f"claude-sandbox.owner={os.getuid()}",
                    *run_args("git-workspace", "touch /workspace/new.txt; exec sleep 300", {"HOST_UID": "4242"}), image],
                   check=True, capture_output=True)
    try:
        for _ in range(120):
            if subprocess.run(["docker", "exec", name, "test", "-e", "/workspace/new.txt"], check=False).returncode == 0:
                break
            time.sleep(1)
        done = subprocess.run([REPO / "plugins/git-workspace/host/changes.py"], env=on_the_service(run_id, "git-workspace"),
                              capture_output=True, text=True, timeout=60, check=False)
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout) == [{"path": "new.txt", "status": "A", "removed": 0, "added": 0}]
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


def test_an_explicit_branch_prefix_is_also_the_identity(image):
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
             BRANCH_PREFIX="feature", RUN_BRANCH="feature/20260102-abc123")  # the core names the branch by it (SET-23)
    assert b.out.splitlines()[:3] == ["feature/20260102-abc123", "feature", "feature@sandbox.local"]
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
             BRANCH_PREFIX="feature", RUN_BRANCH="feature/20260102-abc123",
             GIT_USER_NAME="Bot", GIT_USER_EMAIL="bot@x")  # the project's identity wins
    assert b.out.splitlines()[:3] == ["feature/20260102-abc123", "Bot", "bot@x"]


def test_without_a_base_branch_the_clones_default_branch_is_cut_from(image):
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git")  # a URL repo's run
    assert b.out.splitlines()[3] == "initial"
    assert "created for this sandbox run (RUN_ID=abc123) off main" in b.briefing


def test_resume_finds_the_runs_branch_and_its_pull_request(image):
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
             RESUME=1, RUN_ID="dead01", RUN_BRANCH="an-agent/20251231-dead01")  # the name the core kept (SET-79)
    assert b.out.splitlines()[0] == "an-agent/20251231-dead01"   # the day it was created
    assert b.out.splitlines()[3] == "previous work"
    assert "resuming an existing sandbox run (RUN_ID=dead01) on its existing branch an-agent/20251231-dead01" \
        in b.briefing
    assert "A pull request is already open for this branch: #7 https://github.com/e2e/repo/pull/7." in b.briefing


def test_the_branch_guard_lets_the_agent_push_only_its_own_branch(image):
    probe = """cd /workspace && git clone -q --bare /srv/origin.git /tmp/o.git && git remote set-url origin /tmp/o.git
git commit -q --allow-empty -m work
git push -q origin "$AGENT_BRANCH" 2>/dev/null; echo "own=$?"
git push -q origin HEAD:main 2>/dev/null; echo "main=$?"
git push -q --no-verify origin HEAD:main 2>/dev/null; echo "no-verify=$?" """  # a guardrail, not a wall
    assert boot(image, "git-workspace", probe, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
                BRANCH_GUARD="1").out.splitlines() == ["own=0", "main=1", "no-verify=0"]
    assert boot(image, "git-workspace", probe, REPO_URL="/srv/origin.git",
                BASE_BRANCH="main").out.splitlines() == ["own=0", "main=0", "no-verify=0"]
