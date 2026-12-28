"""Acceptance tests of REQUIREMENTS.md's Plugins › token-auth › Choosing a role's GitHub permissions
(TOK-41..TOK-52, TOK-62, TOK-70, TOK-71): the settings form in a real browser, a role's github-app
token for project group "work" (whose projects' repos are acme/widgets and other/thing) and the
group's own token without a role, the server asking a stand-in GitHub (conftest.py)."""
import json
import time

ROLE = "groupSettings.work.plugins.token-auth.tokens.0.permissions"
GROUP = "plugins.token-auth.hostTokens.0.permissions"
GH = {"kind": "github-app", "auth": "coder"}
REVIEW = {"contents": "read", "pull_requests": "write", "issues": "read", "actions": "read", "checks": "read", "statuses": "read"}


def rows(page, card="group-work"):
    """The permissions listed: each row's GitHub key (its title, on hover) and readable name."""
    return page.eval_on_selector_all(f"[data-card='{card}'] .permissions tbody th[title]",
                                     "ths => ths.map(th => [th.getAttribute('title'), th.querySelector('.name').textContent])")


def box(page, name, key, level):
    return page.locator(f"input[name='{name}.{key}.{level}']")


def boxes(page, name, key):
    """A permission's (Read, Write) boxes: whether each is ticked."""
    return box(page, name, key, "read").is_checked(), box(page, name, key, "write").is_checked()


def saved_permissions(page):
    return json.loads(page.roles_file.read_text())["coder"]["groupSettings"]["work"]["plugins"]["token-auth"]["tokens"][0].get("permissions")


def notes(page, card="group-work"):
    return page.eval_on_selector_all(f"[data-card='{card}'] .permissions .note", "ns => ns.map(n => n.textContent)")


def asked_about_the_groups_repos(page):
    """The server asked GitHub, with the App's key, about each repo of group work's projects, which it
    takes from each project file's own `repo` (CFG-04): what the permissions listed rest on."""
    want = {"/repos/acme/widgets/installation", "/repos/other/thing/installation"}
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        asked = {path for path, app in page.github.requests if app == "7"}
        if want <= asked:
            return
        time.sleep(0.2)
    raise AssertionError(f"GitHub was not asked about the group's projects' repos (their project files' `repo`, "
                         f"CFG-04): asked {sorted(asked)}")


def test_TOK_41_TOK_42_TOK_43_TOK_44_TOK_48_a_roles_token_lists_what_the_installations_accepted_and_what_it_has(settings):
    settings.role({**GH, "permissions": {"issues": "read", "deployments": "write"}})
    settings.open_role()
    asked_about_the_groups_repos(settings)
    settings.wait_for_selector("[data-card='group-work'] .permissions .gone")
    # TOK-41: GitHub asked, with the App's key, about each repo of the group's projects.
    asked = {path for path, app in settings.github.requests if app == "7"}
    assert asked == {"/repos/acme/widgets/installation", "/repos/other/thing/installation"}
    # TOK-42: the union of what was accepted, of the token's permissions and of metadata; TOK-43: each
    # by its readable name, GitHub's key on hover.
    listed = dict(rows(settings))
    assert set(listed) == {"contents", "pull_requests", "issues", "checks", "statuses", "pages", "metadata", "deployments"}
    assert (listed["pull_requests"], listed["statuses"], listed["deployments"]) == ("Pull requests", "Commit statuses", "Deployments")
    # TOK-43: ticked as the saved permissions have them.
    assert boxes(settings, ROLE, "issues") == (True, False)
    assert boxes(settings, ROLE, "deployments") == (True, True)
    assert boxes(settings, ROLE, "contents") == (False, False)
    # TOK-44: marked with the repos whose installation lacks them.
    for key in ("issues", "checks", "statuses", "pages"):
        row = settings.locator(f"[data-card='group-work'] .permissions tbody th[title='{key}']")
        assert "other/thing" in row.inner_text() and "acme/widgets" not in row.inner_text()
    assert "other/thing" not in settings.locator("[data-card='group-work'] .permissions tbody th[title='contents']").inner_text()
    # TOK-48: metadata, Read ticked, Write not, neither to be changed.
    assert boxes(settings, ROLE, "metadata") == (True, False)
    assert box(settings, ROLE, "metadata", "read").is_disabled() and box(settings, ROLE, "metadata", "write").is_disabled()


def test_TOK_52_TOK_42_an_unset_tokens_boxes_are_its_access_and_the_first_change_sets_them_all(settings):
    settings.role({**GH, "access": "review"})
    settings.open_role()
    asked_about_the_groups_repos(settings)
    settings.wait_for_selector("[data-card='group-work'] .permissions .gone")
    listed = {k for k, _ in rows(settings)}
    assert {"contents", "pull_requests", "issues", "actions", "checks", "statuses", "pages", "metadata"} <= listed  # TOK-42
    assert boxes(settings, ROLE, "pull_requests") == (True, True) and boxes(settings, ROLE, "contents") == (True, False)
    assert boxes(settings, ROLE, "actions") == (True, False) and boxes(settings, ROLE, "pages") == (False, False)
    box(settings, ROLE, "pages", "read").check()
    settings.save()
    assert saved_permissions(settings) == {**REVIEW, "pages": "read"}


def test_TOK_45_TOK_46_TOK_71_a_box_ticked_or_unticked_sets_its_permission(settings):
    settings.role({**GH, "permissions": {"contents": "write", "pages": "write", "pull_requests": "read"}})
    settings.open_role()
    asked_about_the_groups_repos(settings)
    box(settings, ROLE, "issues", "write").check()            # TOK-45: Write ticks Read too
    assert boxes(settings, ROLE, "issues") == (True, True)
    box(settings, ROLE, "pages", "read").uncheck()            # TOK-46: unticking Read unticks Write
    assert boxes(settings, ROLE, "pages") == (False, False)
    box(settings, ROLE, "contents", "write").uncheck()        # TOK-71: unticking Write leaves read
    assert boxes(settings, ROLE, "contents") == (True, False)
    box(settings, ROLE, "checks", "read").check()             # TOK-71: ticking Read sets read
    assert boxes(settings, ROLE, "checks") == (True, False)
    settings.save()
    assert saved_permissions(settings) == {"contents": "read", "pull_requests": "read", "issues": "write", "checks": "read"}


def test_TOK_50_a_warning_names_what_gh_and_the_dashboard_need_below_read_and_saving_goes_on(settings):
    settings.role({**GH, "permissions": {"contents": "write", "pull_requests": "write", "checks": "read", "statuses": "read"}})
    settings.open_role()
    asked_about_the_groups_repos(settings)
    assert not [n for n in notes(settings) if "Below read" in n]
    box(settings, ROLE, "checks", "read").uncheck()
    box(settings, ROLE, "statuses", "read").uncheck()
    [warning] = [n for n in notes(settings) if "Below read" in n]
    assert "Checks" in warning and "Commit statuses" in warning and "Contents" not in warning
    settings.save()  # it does not block saving
    assert saved_permissions(settings) == {"contents": "write", "pull_requests": "write"}


def test_TOK_51_TOK_62_the_allowed_and_denied_files_show_only_while_contents_is_write(settings):
    settings.role({**GH, "permissions": {"contents": "write"}, "allowedPaths": ["docs/**"], "deniedPaths": ["docs/x/**"]})
    settings.open_role()
    paths = "[data-card='group-work'] .permissions tr.paths"
    assert settings.locator(paths).count() == 2
    texts = settings.locator(paths).all_inner_texts()
    assert "Allowed files" in texts[0] and "Denied files" in texts[1]  # the denied under the allowed
    box(settings, ROLE, "contents", "write").uncheck()
    assert settings.locator(paths).count() == 0
    box(settings, ROLE, "contents", "write").check()
    assert settings.locator(paths).count() == 2


def test_TOK_49_where_some_repos_permissions_cannot_be_fetched_the_form_says_why_and_keeps_the_saved_ones(settings):
    del settings.github.accepted["other/thing"]  # the App is not installed on it
    settings.role({**GH, "permissions": {"deployments": "write"}})
    settings.open_role()
    asked_about_the_groups_repos(settings)
    settings.wait_for_selector("[data-card='group-work'] .permissions .problem")
    [why] = [n for n in notes(settings) if "other/thing" in n]
    assert "not installed" in why
    assert {"deployments", "contents", "metadata"} <= {k for k, _ in rows(settings)}
    assert boxes(settings, ROLE, "deployments") == (True, True)
    settings.save()
    assert saved_permissions(settings) == {"deployments": "write"}  # kept as saved


def test_TOK_49_without_the_apps_key_the_form_says_why_and_lists_the_tokens_permissions(settings):
    settings.key.unlink()
    settings.role({**GH, "access": "read"})
    settings.open_role()
    settings.wait_for_selector("[data-card='group-work'] .permissions .problem")
    assert [n for n in notes(settings) if "Could not list" in n]
    assert {"contents", "pull_requests", "issues", "actions", "checks", "statuses", "metadata"} <= {k for k, _ in rows(settings)}
    assert boxes(settings, ROLE, "contents") == (True, False)


def test_TOK_70_a_groups_token_without_a_role_asks_github_nothing_and_lists_its_own_permissions(settings):
    settings.group({**GH, "permissions": {"issues": "read", "pull_requests": "write"}})
    settings.open_group()
    card = "plugin-token-auth"
    assert {k for k, _ in rows(settings, card)} == {"issues", "pull_requests", "metadata"}
    assert [n for n in notes(settings, card) if "listed on a role" in n]
    assert settings.github.requests == []
    assert boxes(settings, GROUP, "pull_requests") == (True, True)


def test_WEB_74_a_roles_section_of_a_group_has_its_authentication_methods(settings):
    """WEB-74: the role form's section of group work has token-auth's authentication methods."""
    settings.click("button[aria-label='Roles']")
    settings.click("button[aria-label='Edit role coder']")
    settings.wait_for_selector("dialog[open] form h2:text-is('coder')")
    settings.click("[data-nav='group-work']")
    assert "Authentication methods" in settings.inner_text("[data-card='group-work']")
