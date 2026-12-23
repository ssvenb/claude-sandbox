"""REQUIREMENTS.md › Plugins › orchestrator: the settings form's choice of the roles an orchestrator
may start (ORC-83), in a real browser (conftest.py's `settings`: the web UI's server serving a home of
the test's own, project group work). Which roles orchestrate a group is their own
`groupSettings.<group>.orchestrates` (ORC-222), not the orchestrator plugin's switch."""
import json

ROLES = {
    # the role edited: an orchestrator for both groups, its orchestrator plugin switched on for both
    "coder": {"groupSettings": {g: {"orchestrates": True, "plugins": {"orchestrator": {"enabled": True}}} for g in ("work", "home")}},
    "lead": {"groupSettings": {"work": {"orchestrates": True}}},        # orchestrates work, no plugin switched on
    "homelead": {"groupSettings": {"home": {"orchestrates": True}}},   # orchestrates home
    # the orchestrator plugin switched on for work, but orchestrates no group: a role it may start
    "helper": {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}},
    "reviewer": {},
}


def boxes(page, group):
    """The orchestrator's `roles` boxes in the role's section for `group`: {role: ticked}."""
    prefix = f"groupSettings.{group}.plugins.orchestrator.roles."
    page.wait_for_selector(f"input[name^='{prefix}']")
    return dict(page.eval_on_selector_all(
        f"[data-card='group-{group}'] input[type=checkbox][name^='{prefix}']",
        f"bs => bs.map(b => [b.name.slice({len(prefix)}), b.checked])"))


def settled_boxes(page, group, expected, within=10):
    """boxes(), once they are `expected` or `within` seconds have passed: which roles orchestrate a
    group comes from the page's pushed state, which may lag the roles.json just written."""
    for _ in range(within * 10):
        seen = boxes(page, group)
        if seen == expected:
            break
        page.wait_for_timeout(100)
    return seen


def test_ORC_83_ORC_222_the_roles_choice_lists_only_the_roles_the_orchestrator_may_start_for_the_group(settings):
    """ORC-83, ORC-222: neither the role being edited nor a role that orchestrates that group (its
    `orchestrates`, whatever its orchestrator plugin's switch); a role with the orchestrator plugin
    switched on but not orchestrating the group is offered; every box ticked while `roles` is not set."""
    home = settings.roles_file.parent
    (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    (home / "groups/home.json").write_text("{}")
    settings.roles_file.write_text(json.dumps(ROLES))
    settings.click("button[aria-label='Roles']")
    settings.click("button[aria-label='Edit role coder']")
    settings.wait_for_selector("dialog[open] form h2:text-is('coder')")
    settings.click("[data-nav='group-work']")
    work = {"helper": True, "homelead": True, "reviewer": True}
    assert settled_boxes(settings, "work", work) == work
    settings.click("[data-nav='group-home']")
    home_ = {"helper": True, "lead": True, "reviewer": True}
    assert settled_boxes(settings, "home", home_) == home_
