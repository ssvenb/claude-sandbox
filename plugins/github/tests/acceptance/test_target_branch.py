"""Acceptance tests of REQUIREMENTS.md's Settings › Target branch, SET-15 (with GH-08): a pull request
the agent opens with the github plugin's `gh` (bin/gh, as the image installs it ahead of the real
one) on the run's repo, naming no base of its own, targets the run's target branch where it is its
role's (the core's TARGET_BRANCH), and otherwise leaves the base to GitHub. The real gh is a stand-in
that records its arguments."""
import os
import subprocess

import pytest
from support.harness import REPO

OWN = "https://github.com/Acme/widgets.git"


@pytest.fixture
def gh(tmp_path):
    """`gh(*args, target=…)`: bin/gh run in a clone of the run's repo, TARGET_BRANCH `target` (unset
    where None): the arguments the real gh was called with."""
    real = tmp_path / "real-gh"
    real.write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done >"${0%/*}/args"\n')
    real.chmod(0o755)
    all_token = tmp_path / "all"
    all_token.write_text("ghs_all\n")
    script = (REPO / "plugins/github/bin/gh").read_text()
    script = script.replace("real=/usr/bin/gh", f"real={real}").replace(
        "all=/run/credentials/github-token-all", f"all={all_token}")
    wrapper = tmp_path / "gh"
    wrapper.write_text(script)
    wrapper.chmod(0o755)
    own = tmp_path / "own"
    subprocess.run(["git", "init", "-q", str(own)], check=True)
    subprocess.run(["git", "-C", str(own), "remote", "add", "origin", OWN], check=True)

    def call(*args, target=None):
        env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "TARGET_BRANCH")}
        env["REPO_URL"] = OWN
        if target is not None:
            env["TARGET_BRANCH"] = target
        subprocess.run([str(wrapper), *args], cwd=own, env=env, capture_output=True, text=True, check=True)
        return (tmp_path / "args").read_text().splitlines()
    return call


def test_SET_15_a_pull_request_naming_no_base_targets_the_roles_target_branch(gh):
    """SET-15: TARGET_BRANCH dev (the role's target branch): `gh pr create` gets `--base dev`."""
    args = gh("pr", "create", "--title", "t", "--body", "b", target="dev")
    assert args[:2] == ["pr", "create"]
    assert "--base" in args and args[args.index("--base") + 1] == "dev", args


@pytest.mark.parametrize("own_base", [["--base", "main"], ["--base=main"], ["-B", "main"]])
def test_SET_15_a_pull_request_naming_its_own_base_keeps_it(gh, own_base):
    """SET-15: a base of the call's own: kept, no other added."""
    args = gh("pr", "create", "--title", "t", *own_base, target="dev")
    assert "dev" not in args, args
    assert sum(a.startswith(("--base", "-B")) for a in args) == 1, args


@pytest.mark.parametrize("target", [None, ""])
def test_SET_15_on_the_repos_default_branch_the_base_is_left_to_the_forge(gh, target):
    """SET-15: no TARGET_BRANCH (the run's target branch is the repo's default one, SET-37): no
    `--base` is added, GitHub's default branch being the base."""
    args = gh("pr", "create", "--title", "t", target=target)
    assert not any(a.startswith(("--base", "-B")) for a in args), args


def test_SET_15_GH_08_SET_76_a_pull_request_naming_no_base_targets_the_target_branch_the_run_was_given(run, gh):
    """SET-15, GH-08, SET-76: a run started with `run.sh --target integration/x` (its role setting no
    target branch): its container's TARGET_BRANCH is integration/x, and `gh pr create` there, naming
    no base, gets `--base integration/x`."""
    done = run({"plugins": {"git-workspace": {"repo": OWN}, "github": {"enabled": True}}}, "--target", "integration/x")
    assert done.returncode == 0, done.stderr
    assert done.env.get("TARGET_BRANCH") == "integration/x", done.env
    args = gh("pr", "create", "--title", "t", target=done.env["TARGET_BRANCH"])
    assert "--base" in args and args[args.index("--base") + 1] == "integration/x", args
