"""REQUIREMENTS.md › Plugins › orchestrator: the settings form's choice of the roles an orchestrator
may start (ORC-83), in a real browser (conftest.py's `settings`: the web UI's server serving a home of
the test's own, project group work)."""
import json

ROLES = {
    # the role edited: an orchestrator for both groups
    "coder": {"groupSettings": {g: {"plugins": {"orchestrator": {"enabled": True}}} for g in ("work", "home")}},
    "lead": {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}},       # an orchestrator for work
    "homelead": {"groupSettings": {"home": {"plugins": {"orchestrator": {"enabled": True}}}}},   # an orchestrator for home
    "reviewer": {},
}


def boxes(page, group):
    """The orchestrator's `roles` boxes in the role's section for `group`: {role: ticked}."""
    prefix = f"groupSettings.{group}.plugins.orchestrator.roles."
    page.wait_for_selector(f"input[name^='{prefix}']")
    return dict(page.eval_on_selector_all(
        f"[data-card='group-{group}'] input[type=checkbox][name^='{prefix}']",
        f"bs => bs.map(b => [b.name.slice({len(prefix)}), b.checked])"))


def test_ORC_83_the_roles_choice_lists_only_the_roles_the_orchestrator_may_start_for_the_group(settings):
    """ORC-83: neither the role being edited nor a role with the orchestrator enabled for that
    group; every box ticked while `roles` is not set."""
    home = settings.roles_file.parent
    (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    (home / "groups/home.json").write_text("{}")
    settings.roles_file.write_text(json.dumps(ROLES))
    settings.click("button[aria-label='Roles']")
    settings.click("button[aria-label='Edit role coder']")
    settings.wait_for_selector("dialog[open] form h2:text-is('coder')")
    settings.click("[data-nav='group-work']")
    assert boxes(settings, "work") == {"homelead": True, "reviewer": True}
    settings.click("[data-nav='group-home']")
    assert boxes(settings, "home") == {"lead": True, "reviewer": True}
