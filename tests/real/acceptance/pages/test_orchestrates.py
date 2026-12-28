"""That a role orchestrates a group by its `orchestrates` setting and not by the orchestrator plugin's switch (REQUIREMENTS.md: WEB-292, ORC-222), as the web UI server answers it; the
setting itself: drivers/web's test_orchestrates_and_new_projects.py."""
import json

from support.harness import load

_without = load("drivers/web/tests/acceptance/test_orchestrates_and_new_projects.py")
home, roles_info = _without.home, _without.roles_info


def test_WEB_292_ORC_222_the_orchestrator_plugins_switch_alone_does_not_make_a_role_orchestrate(ui):
    """WEB-292, ORC-222: helper has the orchestrator plugin switched on for work but no `orchestrates`:
    the server answers that it orchestrates no group (the plugin's switch is not the role's setting)."""
    (home(ui) / "roles.json").write_text(json.dumps({
        "helper": {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}}}))
    assert roles_info(ui) == {"helper": []}, \
        "a role with only the orchestrator plugin switched on is answered as orchestrating the group"
