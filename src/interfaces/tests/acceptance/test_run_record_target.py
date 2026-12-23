"""Acceptance tests of SET-88 (REQUIREMENTS.md › Settings › Run branch): a run's record keeps its target
branch as SET-13 resolves it, `{branch}` expanded, else a mark that it is the repo's default branch; a
resume keeps it as it is and adds none.

The record's format of it (as the user settled it): a named target is `"target": "<branch>"` (each
`{branch}` replaced by RUN_BRANCH); a default-branch target is `"target_default": true` with no
`target` key; a record created before SET-88 has neither key.

Through a run as a session starts it (the driver interface's run), against the stand-in docker, with
no git-workspace plugin (SET-88: whether or not it runs): the record it leaves at
~/.local/state/claude-sandbox/runs/<RUN_ID>.json."""
import json

PROJECT = "projt8"
BRANCH = "feature/tt8"


def path_of(configured, run_id):
    return configured.sb.home / ".local/state/claude-sandbox/runs" / f"{run_id}.json"


def record_of(configured, run_id) -> dict:
    path = path_of(configured, run_id)
    assert path.is_file(), f"no record of run {run_id} at {path}"
    return json.loads(path.read_text())


def setup(configured, target=None, **project):
    configured.projects = {PROJECT: {"group": "g", **project}}
    configured.roles = {"r": {"groupSettings": {"g": {"targetBranch": target}}} if target else {}}
    return configured


def named(record, name):
    return record.get("target") == name and "target_default" not in record


def marked_default(record):
    return record.get("target_default") is True and "target" not in record


def test_SET_88_the_target_the_run_is_given_is_kept_by_name(configured):
    """SET-88, SET-76: `--target rel/given` (over the role's targetBranch dev): the record keeps
    `"target": "rel/given"`, no default-branch mark."""
    setup(configured, target="dev")
    configured.run("--project", PROJECT, "--run-id", "0b8801", "--branch", BRANCH, "--target", "rel/given").ok()
    record = record_of(configured, "0b8801")
    assert named(record, "rel/given"), f"SET-88: the given target is not kept as target: {record}"


def test_SET_88_the_roles_target_branch_is_kept_with_branch_expanded(configured):
    """SET-88, SET-13, SET-16: the role's targetBranch `integration/{branch}`, the run on feature/tt8 with
    no git-workspace plugin: the record keeps `"target": "integration/feature/tt8"`."""
    setup(configured, target="integration/{branch}")
    configured.run("--project", PROJECT, "--run-id", "0b8802", "--branch", BRANCH).ok()
    record = record_of(configured, "0b8802")
    assert named(record, f"integration/{BRANCH}"), \
        f"SET-88: the role's target, {{branch}} expanded to {BRANCH}, is not kept as target: {record}"


def test_SET_88_without_branch_the_roles_target_is_expanded_with_the_runs_own_branch(configured):
    """SET-88, SET-80: no --branch: `{branch}` is replaced by RUN_BRANCH, the run's own branch name."""
    setup(configured, target="integration/{branch}")
    done = configured.run("--project", PROJECT, "--run-id", "0b8803").ok()
    record = record_of(configured, "0b8803")
    own = done.env["RUN_BRANCH"]
    assert named(record, f"integration/{own}"), f"SET-88: not expanded with RUN_BRANCH ({own}): {record}"


def test_SET_88_no_target_named_is_kept_as_the_default_branch_mark(configured):
    """SET-88, SET-13: no --target and a role with no targetBranch: the record keeps
    `"target_default": true` and no `target`."""
    setup(configured)
    configured.run("--project", PROJECT, "--run-id", "0b8804", "--branch", BRANCH).ok()
    record = record_of(configured, "0b8804")
    assert marked_default(record), f"SET-88: no default-branch mark (target_default) kept: {record}"


def test_SET_88_role_target_branch_false_is_kept_as_the_default_branch_mark(configured):
    """SET-88, SET-17: the role's targetBranch dev, but the project's roleTargetBranch false: the
    target is the default branch, kept as the mark."""
    setup(configured, target="dev", roleTargetBranch=False)
    configured.run("--project", PROJECT, "--run-id", "0b8805", "--branch", BRANCH).ok()
    record = record_of(configured, "0b8805")
    assert marked_default(record), f"SET-88: roleTargetBranch false not kept as the default-branch mark: {record}"


def test_SET_88_a_resume_keeps_the_target_as_it_is(configured):
    """SET-88: created with `--target rel/one`, resumed with `--target rel/two` and the role's
    targetBranch changed: the record still keeps `"target": "rel/one"`."""
    setup(configured, target="dev")
    configured.run("--project", PROJECT, "--run-id", "0b8806", "--branch", BRANCH, "--target", "rel/one").ok()
    assert named(record_of(configured, "0b8806"), "rel/one"), record_of(configured, "0b8806")
    configured.roles = {"r": {"groupSettings": {"g": {"targetBranch": "other"}}}}
    configured.run("--project", PROJECT, "--resume", "0b8806", "--target", "rel/two").ok()
    record = record_of(configured, "0b8806")
    assert named(record, "rel/one"), f"SET-88: the resume changed the kept target: {record}"


def test_SET_88_a_resume_adds_no_target_to_a_record_that_keeps_none(configured):
    """SET-88: a run created with a target, whose record keeps none (created before SET-88: both keys
    taken out), resumed: its record still keeps neither `target` nor `target_default`."""
    setup(configured, target="dev")
    configured.run("--project", PROJECT, "--run-id", "0b8807", "--branch", BRANCH, "--target", "rel/x").ok()
    record = record_of(configured, "0b8807")
    assert named(record, "rel/x"), f"SET-88: the given target is not kept as target: {record}"
    path = path_of(configured, "0b8807")
    path.write_text(json.dumps({k: v for k, v in record.items() if k not in ("target", "target_default")}))
    configured.run("--project", PROJECT, "--resume", "0b8807", "--branch", BRANCH).ok()
    again = record_of(configured, "0b8807")
    assert "target" not in again and "target_default" not in again, f"SET-88: the resume added a target: {again}"
