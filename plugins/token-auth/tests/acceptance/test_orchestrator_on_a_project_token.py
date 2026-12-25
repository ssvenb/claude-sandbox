"""REQUIREMENTS.md › Plugins › orchestrator › Orchestrator runs and › token-auth: the github-app token of
a project group's run started on one of the group's projects (ORC-231: `run.sh --group <group> --role
<role> --project <project>`), minted through token-auth (conftest.py's stand-in GitHub App, and its
probe plugin that asks the token interface): ORC-54, TOK-69, and TOK-21, TOK-35, TOK-36, which no longer
hold for a project group's run.

The project "project" (group "test", its repo acme/widgets, owned by installation 7) is the group's;
role "test" orchestrates the group (ORC-222); the App's first installation is 9 (other/thing's)."""
import json
import os

import pytest
from acceptance.services import settings_of

GH = {"kind": "github-app", "auth": "coder"}
READ_ALL = {"contents": "read", "pull_requests": "read", "issues": "read", "actions": "read", "checks": "read",
            "statuses": "read", "metadata": "read"}


def on_the_project(run, entry):
    """The group's run of role test on project "project" (its repo acme/widgets), the role's tokens
    `entry`, the role orchestrating the group; the project's file where `--project` finds it."""
    config = run.tokens(entry)
    sb = run.sb

    def project_file():
        projects = settings_of(sb) / "projects"
        projects.mkdir(exist_ok=True)
        (projects / "project.json").unlink(missing_ok=True)
        os.symlink(sb.tmp / "project.json", projects / "project.json")
        roles = json.loads((settings_of(sb) / "roles.json").read_text() or "{}")
        roles.setdefault("test", {}).setdefault("groupSettings", {}).setdefault("test", {})["orchestrates"] = True
        (settings_of(sb) / "roles.json").write_text(json.dumps(roles))

    return run("--group", "test", "--role", "test", "--project", "project", config=config, edit=project_file,
               PROBE_ASK="github-app:repo")


@pytest.mark.parametrize("access", ["read", "write"])
def test_ORC_54_TOK_69_a_group_run_on_a_project_mints_from_the_installation_owning_its_repo_over_every_repo(
        run, github_api, access):
    """ORC-54, TOK-69 (ORC-231): the group's run started on project acme/widgets, the App's first
    installation 9 (another's): github-token comes from installation 7, the one that owns the run's
    repo (TOK-10), minted as github-token-all is (TOK-33): no repositories named (every repo of that
    installation), every repository permission read, issues written where the token writes."""
    github_api.order = [9, 7]
    done = run.ok(on_the_project(run, {**GH, "access": access}))
    assert run.answer(done, "repo")["token"].startswith("ghs_7_"), done.probe
    minted = github_api.minted()
    assert [r["path"] for r in minted] == ["/app/installations/7/access_tokens"], minted
    assert minted[0]["body"].get("repositories") is None, minted[0]["body"]
    assert minted[0]["body"].get("permissions") == {**READ_ALL, "issues": access}, minted[0]["body"]


def test_TOK_21_TOK_36_TOK_69_a_group_run_on_a_project_is_not_scoped_to_its_repo_nor_given_its_access(run, github_api):
    """TOK-21, TOK-36 (no longer for a project group's run), TOK-69: the group's run on acme/widgets,
    its entry's access `review` and no permissions: github-token is not scoped to acme/widgets nor
    asked with review's permissions (pull requests write, the rest read), but minted as
    github-token-all is (TOK-33): read on every repository permission, issues written (the entry
    writes pull requests)."""
    done = run.ok(on_the_project(run, {**GH, "access": "review"}))
    assert run.answer(done, "repo")["token"].startswith("ghs_7_"), done.probe
    asked = [(r["body"].get("permissions"), r["body"].get("repositories")) for r in github_api.minted()]
    assert asked == [({**READ_ALL, "issues": "write"}, None)], asked


def test_TOK_35_TOK_69_a_group_run_on_a_project_is_not_asked_its_entrys_permissions_exactly(run, github_api):
    """TOK-35 (no longer for a project group's run), TOK-69: the entry's `permissions` contents write
    alone: the group's run on acme/widgets gets github-token as github-token-all is minted (TOK-33):
    every repository permission read, issues written as one is written, no repositories named."""
    done = run.ok(on_the_project(run, {**GH, "permissions": {"contents": "write"}}))
    assert run.answer(done, "repo")["token"].startswith("ghs_7_"), done.probe
    asked = [(r["body"].get("permissions"), r["body"].get("repositories")) for r in github_api.minted()]
    assert asked == [({**READ_ALL, "issues": "write"}, None)], asked
