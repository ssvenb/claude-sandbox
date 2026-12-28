"""DEV-80, DEV-83 and DEV-84, which the driver interface's test of a branch's demo lock checks on the stand-ins and may not name (CMP-08), by their names."""
from support.harness import load

from acceptance.interfaces_fixtures import configured, own_checkout  # noqa: F401  the stand-ins' checkout, not this folder's

_locks = load("src/interfaces/driver/tests/acceptance/test_run_plan_job.py")
planned = _locks.planned  # a fixture, by name


def test_DEV_80_DEV_83_DEV_84_a_start_refused_for_a_branchs_demo_lock_names_the_branch_and_who_holds_it(planned):  # noqa: F811
    """DEV-80, DEV-83, DEV-84: one running session has a demo on fix/x; another start there is refused, naming the branch and that session's run, and there is no session of it."""
    _locks.test_DEV_80_DEV_83_USR_02_a_run_whose_plan_has_a_demo_holds_its_branch_against_another(planned)
