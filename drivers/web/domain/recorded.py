"""The runs whose records this machine keeps (the driver interface's records: SET-82, SET-83, SET-87),
as the dashboard asks them: which run works on a branch of a project (WEB-44, WEB-150, WEB-161..WEB-163,
GH-16), whether a run's record keeps its own branch name (WEB-127, WEB-168, SET-81), and a run's parent
(WEB-312, WEB-313)."""
import datetime
import os

from domain import projects

from interfaces.driver.host import records
from interfaces.driver.host.delegation import orchestrates


def _env():
    return dict(os.environ)


def record(run_id):
    """A run's record, None for none (or no run id). Die where it cannot be read (SVC-69), as every() too."""
    return records.record(_env(), run_id) if run_id else None


def every() -> dict:
    """{RUN_ID: record} of every run whose record this machine keeps: asked once by who needs several."""
    return records.records(_env())


def works_on(rec, project=""):
    """The branch a run works on as its record keeps it (SET-82, SET-86), in `project` where one is
    named (a record of another project's run: ""); "" for a run of no record."""
    if rec is None or (project and records.project_of(rec) not in ("", project)):
        return ""
    return records.works_on(rec)


def own_branch(rec) -> str:
    """The run's own branch name as its record keeps it, which a resume needs (SET-81); "" where it keeps none."""
    return rec["branch"] if rec and isinstance(rec.get("branch"), str) else ""


def started_at(rec) -> float:
    """When a run was last started or resumed (SET-87), as an epoch; 0 for a record that keeps none."""
    value = rec.get("started")
    if not isinstance(value, str):
        return 0.0
    try:
        at = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return (at if at.tzinfo else at.replace(tzinfo=datetime.timezone.utc)).timestamp()


def group_of(rec, roles=None) -> str:
    """The project group whose run a record's is: "" for a project's run. A project group's run
    started on a project (its `on`) is of that project's group; one on no project (its project kept
    as none) of the group its role orchestrates; the group the record keeps (runs.py's "group") first."""
    if isinstance(rec.get("group"), str) and rec["group"]:
        return rec["group"]
    on = rec.get("on")
    if isinstance(on, dict) and isinstance(on.get("project"), str) and on["project"]:
        return projects.group_of(on["project"])
    if rec.get("project") != "":
        return ""
    role = rec.get("role") if isinstance(rec.get("role"), str) else ""
    found = orchestrates((roles or {}).get(role) or {}) if role else []
    return found[0] if found else ""


def summary(run_id, rec, roles=None) -> dict:
    """What the dashboard reads of a run's record."""
    text = lambda k: rec.get(k) if isinstance(rec.get(k), str) else ""  # noqa: E731
    return {"run_id": run_id, "project": records.project_of(rec), "group": group_of(rec, roles),
            "branch": records.works_on(rec), "own": bool(text("branch")), "role": text("role"),
            "parent": text("parent"), "started": started_at(rec), "deleted": rec.get(records.DELETED) is True}


def listed(recs) -> list:
    """The runs of `recs` (every()), each as summary() says it."""
    try:
        roles = projects._roles()
    except ValueError:
        roles = {}
    return [summary(r, rec, roles if isinstance(roles, dict) else {}) for r, rec in recs.items()]
