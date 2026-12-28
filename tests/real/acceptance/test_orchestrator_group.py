"""A project's run as a role that orchestrates its group, or does not, with the orchestrator plugin on for it (REQUIREMENTS.md: ORC-157, ORC-222), through run.sh itself:
the command line driver's tests of the same (drivers/cli's test_orchestrator_group.py, without a plugin), with that plugin in their checkout."""
import shutil

import pytest
from support.harness import REPO, load

from acceptance.checkout import IGNORE, stood_in

_fixtures, _without = load("drivers/cli/tests/acceptance/conftest.py"), load("drivers/cli/tests/acceptance/test_orchestrator_group.py")
cli, state, token_broker = _fixtures.cli, _fixtures.state, _fixtures.token_broker


@pytest.fixture
def own_checkout(sb):
    copy = stood_in(sb.tmp / "checkout")
    shutil.copytree(REPO / "plugins/orchestrator", copy.plugins / "orchestrator", ignore=IGNORE)
    return copy


@pytest.fixture
def plugins():
    return {"orchestrator": {"enabled": True}}


test_ORC_157_ORC_222_with_the_plugin_an_orchestrators_project_run_stops = _without.test_ORC_157_a_projects_run_as_an_orchestrator_role_of_its_group_stops_naming_the_groups_run
test_ORC_157_ORC_222_the_plugin_alone_makes_no_orchestrator = _without.test_ORC_157_a_projects_run_as_another_role_of_the_group_is_no_orchestrator_and_starts
