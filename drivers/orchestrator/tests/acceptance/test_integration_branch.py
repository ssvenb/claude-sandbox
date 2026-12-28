"""REQUIREMENTS.md › Plugins › orchestrator (ORC-180..ORC-186, ORC-189): an orchestrator's integration branch, which its `create_branch` has
created and into which its `merge_pull_request` has merged, the whole way from its agent's MCP server
through the forge operations it asks for (`views.provided`, PLG-58) to their provider: a stand-in
provider plugin of the test's own for ORC-180..ORC-189 (no forge named: plugin-agnostic, ORC-183;
conftest.py: the fixture `orchestrator`).

The orchestrator's run abc123 was created on 2026-12-10, its group work's branchPrefix then lead: its
own branch name kept with it, and so its integration branch on project app, is lead/20261210-abc123
(ORC-180, SET-78). How a forge does what is asked is its provider's; ORC-190..ORC-192 are checked at a real one, in tests/real/."""
import pytest


from acceptance.services import EXECUTOR

PR = 5
CREATE, MERGE = "forge.create-branch", "forge.merge"


def asked(o, op=None):
    return [c for c in o.forge_calls() if op is None or c["op"] == op]


# --- ORC-180, ORC-181, ORC-182: create_branch -------------------------------------------------------

def test_ORC_180_ORC_181_create_branch_asks_the_provider_for_the_kept_branch_and_answers_its_name(orchestrator):
    """ORC-180, ORC-181: create_branch on app asks the one provider of `forge.create-branch` for
    `{name: lead/20261210-abc123}`, the run's own branch name as kept (SET-78); it answers `created`
    true: the answer names the branch."""
    o = orchestrator
    o.provider("forger")
    answer, failed = o.agent.tool("create_branch", project="app")
    assert not failed, answer
    assert [(c["plugin"], c["arg"]) for c in asked(o)] == [("forger", {"name": o.integration})], asked(o)
    assert o.integration in o.said(answer), answer
    assert "already" not in o.said(answer).lower(), answer


def test_ORC_180_the_integration_branch_is_the_kept_name_not_one_worked_out_again(orchestrator):
    """ORC-180, SET-79: the group's branchPrefix is boss by now (it was lead when the run was
    created): the integration branch stays the kept lead/20261210-abc123."""
    o = orchestrator
    o.group["branchPrefix"] = "boss"
    o.provider("forger")
    answer, failed = o.agent.tool("create_branch", project="app")
    assert not failed, answer
    assert [c["arg"] for c in asked(o, CREATE)] == [{"name": o.integration}], asked(o)
    o.forge_answer(MERGE, {"merge_commit": "d00d" * 10, "message": "merged it"})
    o.agent.tool("merge_pull_request", project="app", number=PR)
    assert [c["arg"].get("base") for c in asked(o, MERGE)] == [o.integration], asked(o)


def test_ORC_182_create_branch_answered_created_false_says_it_existed_already(orchestrator):
    """ORC-182: the provider answers `created` false: the answer names the branch and says it existed
    already."""
    o = orchestrator
    o.provider("forger")
    o.forge_answer(CREATE, {"created": False, "message": "it is there"})
    answer, failed = o.agent.tool("create_branch", project="app")
    assert not failed, answer
    assert o.integration in o.said(answer) and "already" in o.said(answer).lower(), answer


# --- ORC-186: merge_pull_request ------------------------------------------------------------------------

def test_ORC_180_ORC_186_merge_pull_request_asks_the_provider_and_answers_its_merge_commit_and_message(orchestrator):
    """ORC-186: merge_pull_request on app with number 5 asks the provider of `forge.merge` for
    `{number: 5, base: lead/20261210-abc123}` (ORC-180) and answers with the `merge_commit` and the
    `message` it answers."""
    o = orchestrator
    o.provider("forger")
    o.forge_answer(MERGE, {"merge_commit": "f00d" * 10, "message": "merged pull request 5, said the forge"})
    answer, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert not failed, answer
    assert [(c["plugin"], c["arg"]) for c in asked(o)] == [("forger", {"number": PR, "base": o.integration})], asked(o)
    assert "f00d" * 10 in o.said(answer), answer
    assert "merged pull request 5, said the forge" in o.said(answer), answer


# --- ORC-183: through the driver interface, no plugin code of its own ---------------------------------

def test_ORC_183_JOB_01_the_provider_runs_in_a_job_of_the_users_executor_not_the_orchestrator_driver(orchestrator):
    """ORC-183, JOB-01, SEC-30: create_branch and merge_pull_request: the provider's function runs in a job the polling
    service has the user's job executor run (the executor among the process's ancestors, no service's daemon), never in
    a process of the orchestrator driver's or the delegation service's, nor in one they started."""
    o = orchestrator
    o.provider("forger")
    o.agent.tool("create_branch", project="app")
    o.agent.tool("merge_pull_request", project="app", number=PR)
    calls = asked(o)
    assert [c["op"] for c in calls] == [CREATE, MERGE], calls
    for c in calls:
        pids = [pid for pid, _ in c["lineage"]]
        assert not o.service.pids & set(pids), f"{c['op']}: run by the orchestrator driver or the delegation service: {c['lineage']}"
        assert any(EXECUTOR in cmd for _, cmd in c["lineage"]), f"{c['op']}: not run by the job executor: {c['lineage']}"
        assert not any("/daemon.py" in cmd for _, cmd in c["lineage"]), f"{c['op']}: started by a service: {c['lineage']}"


# --- ORC-184: what makes a project refused -----------------------------------------------------------

@pytest.mark.parametrize("tool, args", [("create_branch", {}), ("merge_pull_request", {"number": PR})],
                         ids=["create_branch", "merge_pull_request"])
def test_ORC_184_a_project_without_a_repo_is_refused_saying_so_asking_no_provider(orchestrator, tool, args):
    """ORC-184: app has no repo (no `repo` in its file, CFG-04): refused, saying so; nothing asked."""
    o = orchestrator
    o.project.pop("repo")
    o.provider("forger")
    refusal, failed = o.agent.tool(tool, project="app", **args)
    assert failed, refusal
    assert "repo" in o.said(refusal).lower(), refusal
    assert asked(o) == []


@pytest.mark.parametrize("tool, args", [("create_branch", {}), ("merge_pull_request", {"number": PR})],
                         ids=["create_branch", "merge_pull_request"])
def test_ORC_184_PLG_59_a_project_whose_plugins_provide_no_forge_operation_is_refused_saying_so(orchestrator, tool, args):
    """ORC-184, PLG-59: no plugin enabled for app's group provides the operation (no
    stand-in on): refused, saying nothing provides it; nothing run."""
    o = orchestrator
    o.provider()
    refusal, failed = o.agent.tool(tool, project="app", **args)
    assert failed, refusal
    assert "provide" in o.said(refusal).lower(), refusal
    assert asked(o) == []


@pytest.mark.parametrize("tool, args, op", [("create_branch", {}, CREATE), ("merge_pull_request", {"number": PR}, MERGE)],
                         ids=["create_branch", "merge_pull_request"])
def test_ORC_184_PLG_60_two_providers_of_the_operation_are_refused_naming_both(orchestrator, tool, args, op):
    """ORC-184, PLG-60: two plugins enabled for app's group provide the operation (forger, smith):
    refused, naming the operation and both; neither run."""
    o = orchestrator
    o.provider("forger", "smith")
    refusal, failed = o.agent.tool(tool, project="app", **args)
    assert failed, refusal
    for name in ("forger", "smith", op):
        assert name in o.said(refusal), f"{name} not named: {refusal}"
    assert asked(o) == []


@pytest.mark.parametrize("tool, args", [("create_branch", {}), ("merge_pull_request", {"number": PR})],
                         ids=["create_branch", "merge_pull_request"])
def test_ORC_181_ORC_186_a_project_outside_the_orchestrators_group_is_refused(orchestrator, tool, args):
    """ORC-181, ORC-186: a project of its group only: nothing asked of a provider."""
    o = orchestrator
    o.project["group"] = "home"
    o.provider("forger")
    refusal, failed = o.agent.tool(tool, project="app", **args)
    assert failed, refusal
    assert asked(o) == []


# --- ORC-185: the pull request's number ----------------------------------------------------------

@pytest.mark.parametrize("number", [0, -1, 2_147_483_648, 1.5, "5", True, None], ids=repr)
def test_ORC_185_a_number_that_is_no_whole_number_from_1_to_2147483647_is_refused(orchestrator, number):
    """ORC-185: refused; no provider asked."""
    o = orchestrator
    o.provider("forger")
    refusal, failed = o.agent.tool("merge_pull_request", project="app", number=number)
    assert failed, refusal
    assert asked(o) == []


def test_ORC_185_ORC_186_the_largest_number_is_taken(orchestrator):
    """ORC-185, ORC-186: 2,147,483,647 is a pull request's number: asked of the provider as it is."""
    o = orchestrator
    o.provider("forger")
    answer, failed = o.agent.tool("merge_pull_request", project="app", number=2_147_483_647)
    assert not failed, answer
    assert [c["arg"] for c in asked(o)] == [{"number": 2_147_483_647, "base": o.integration}], asked(o)


# --- ORC-189: the provider failing ---------------------------------------------------------------------

@pytest.mark.parametrize("tool, args, op", [("create_branch", {}, CREATE), ("merge_pull_request", {"number": PR}, MERGE)],
                         ids=["create_branch", "merge_pull_request"])
def test_ORC_189_PLG_62_a_provider_that_fails_is_answered_with_its_message_in_one_line(orchestrator, tool, args, op):
    """ORC-189, PLG-62: the provider raises (its message two lines): the orchestrator is answered with
    the provider's message in one line, and no branch created nor merge reported."""
    o = orchestrator
    o.provider("forger")
    o.forge_answer(op, {"raise": "the forge said no\nbecause of its rules"})
    answer, failed = o.agent.tool(tool, project="app", **args)
    assert failed, answer
    text = o.said(answer)
    assert "the forge said no" in text and "because of its rules" in text, answer
    assert "\n" not in text.strip(), answer
    assert "d00d" * 10 not in text, answer


@pytest.mark.parametrize("tool, args, op, bad, field", [
    ("create_branch", {}, CREATE, {"message": "no created"}, "created"),
    ("create_branch", {}, CREATE, {"created": "yes", "message": "a string created"}, "created"),
    ("merge_pull_request", {"number": PR}, MERGE, {"message": "no merge commit"}, "merge_commit"),
    ("merge_pull_request", {"number": PR}, MERGE, {"merge_commit": "d00d" * 10}, "message"),
], ids=["create-lacks-created", "create-created-not-boolean", "merge-lacks-merge_commit", "merge-lacks-message"])
def test_ORC_189_PLG_61_a_provider_answer_not_of_the_declared_shape_is_answered_as_failed(orchestrator, tool, args, op, bad, field):
    """ORC-189, PLG-61: the provider's answer lacks a declared field or has one of another type: the
    orchestrator is answered, in one line, that the provider failed, naming the plugin, the operation
    and the field; no branch created nor merge reported."""
    o = orchestrator
    o.provider("forger")
    o.forge_answer(op, bad)
    answer, failed = o.agent.tool(tool, project="app", **args)
    assert failed, answer
    text = o.said(answer)
    assert len(asked(o, op)) == 1, f"the provider was not asked: {asked(o)}"
    for name in ("forger", op, field):
        assert name in text, f"{name!r} not named: {answer}"
    assert "\n" not in text.strip(), answer


# --- ORC-180: a run started on one of its group's projects (ORC-231) ----------------------------------

STARTED_ON = {"project": "app", "branch": "feature/x"}


@pytest.mark.parametrize("orchestrator", [STARTED_ON], indirect=True, ids=["started-on-app-feature-x"])
def test_ORC_180_on_the_project_the_run_was_started_on_the_integration_branch_is_its_RUN_BRANCH(orchestrator):
    """ORC-180 (ORC-231): the run was started on app on branch feature/x (its RUN_BRANCH, SET-80), its
    own branch name lead/20261210-abc123 kept with it: create_branch and merge_pull_request on app ask
    the provider for feature/x, not the run's own branch name."""
    o = orchestrator
    o.provider("forger")
    answer, failed = o.agent.tool("create_branch", project="app")
    assert not failed, answer
    o.forge_answer(MERGE, {"merge_commit": "d00d" * 10, "message": "merged it"})
    answer, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert not failed, answer
    assert [c["arg"] for c in asked(o)] == [{"name": "feature/x"}, {"number": PR, "base": "feature/x"}], asked(o)


@pytest.mark.parametrize("orchestrator", [STARTED_ON], indirect=True, ids=["started-on-app-feature-x"])
def test_ORC_180_on_every_other_project_the_integration_branch_is_the_runs_own_kept_branch_name(orchestrator):
    """ORC-180 (SET-78): the same run (started on app on feature/x): on shop, another project of its
    group, create_branch and merge_pull_request ask the provider for the run's own branch name as
    kept, lead/20261210-abc123, never feature/x."""
    o = orchestrator
    o.provider("forger")
    answer, failed = o.agent.tool("create_branch", project="shop")
    assert not failed, answer
    o.forge_answer(MERGE, {"merge_commit": "d00d" * 10, "message": "merged it"})
    answer, failed = o.agent.tool("merge_pull_request", project="shop", number=PR)
    assert not failed, answer
    assert [c["arg"] for c in asked(o)] == [{"name": o.integration}, {"number": PR, "base": o.integration}], asked(o)
