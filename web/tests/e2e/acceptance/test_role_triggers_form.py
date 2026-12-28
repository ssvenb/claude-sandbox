"""REQUIREMENTS.md › Web UI › WEB-74 and WEB-326: the role form's triggers (`triggers` in roles.json,
ORC-269: a list of `{event, message}`), in a real browser (conftest.py's `settings`: the web UI's
server serving a home of the test's own, role coder, project group work).

What the tests take of the page: the role form's field labelled "Triggers" holds the list, a trigger's
event name an input named `triggers.<index>.event` and its message one (an input or a textarea) named
`triggers.<index>.message`; the field has an "Add" button that adds a trigger and, per trigger, a
button whose label starts with "Remove" that removes it, in the list's order. The event names offered
are the options of the event input's list (its `list` attribute's <datalist>), which leaves the input
free to take any name typed in. A trigger folded away (a row to click open) is opened first."""
import json

from support.standins import PLUGINS

TRIGGERS = [{"event": "a-plugin.pr.ci-passed", "message": "CI passed on #{number} at {head}."},
            {"event": "my.own.event", "message": "Something of my own happened."}]

FIELD = "dialog[open] .field:has(> .label :text-is('Triggers'))"


def declared_events():
    """Every event name the manifest of a plugin under plugins/ declares (PLG-68), enabled or not."""
    names = set()
    for manifest in PLUGINS.glob("*/plugin.json"):
        for listed in (json.loads(manifest.read_text()).get("events") or {}).values():
            names.update(listed)
    return names


def open_coder(page):
    page.click("button[aria-label='Roles']")
    page.click("button[aria-label='Edit role coder']")
    page.wait_for_selector("dialog[open] form h2:text-is('coder')")
    try:
        page.wait_for_selector(FIELD, state="attached", timeout=10_000)
    except Exception:
        raise AssertionError("WEB-74, WEB-326: the role form has no field labelled Triggers") from None


def unfold(page):
    """Opens every trigger folded away, so that its inputs take input."""
    page.evaluate("""() => document.querySelectorAll("dialog[open] [name^='triggers.']").forEach(el => {
      const t = el.closest('.item')?.querySelector(':scope > .head .toggle[aria-expanded=false]');
      if (t) t.click();
    })""")


def shown(page):
    """The triggers the form shows, in order: [(event, message)]."""
    unfold(page)
    return page.evaluate("""() => {
      const at = (i, k) => document.querySelector(`dialog[open] [name='triggers.${i}.${k}']`);
      const all = [];
      for (let i = 0; at(i, 'event') || at(i, 'message'); i++) all.push([at(i, 'event')?.value ?? null, at(i, 'message')?.value ?? null]);
      return all;
    }""")


def save(page):
    page.click("dialog button[type=submit]")
    try:
        page.wait_for_selector("dialog[open]", state="detached", timeout=15_000)
    except Exception:
        said = page.evaluate("() => document.querySelector('dialog[open]')?.innerText.slice(-600)")
        raise AssertionError(f"WEB-326: the role was not saved; the form says: {said}") from None


def saved_triggers(page):
    return json.loads(page.roles_file.read_text())["coder"].get("triggers")


def add(page, event, message):
    """Adds a trigger with the Add button and types in its event name and message."""
    i = len(shown(page))
    page.locator(FIELD).locator("button", has_text="Add").first.click()
    page.wait_for_selector(f"dialog[open] [name='triggers.{i}.event']", state="attached")
    unfold(page)
    page.fill(f"dialog[open] [name='triggers.{i}.event']", event)
    page.fill(f"dialog[open] [name='triggers.{i}.message']", message)


def test_WEB_74_WEB_326_the_role_form_shows_the_roles_triggers_in_order(settings):
    """WEB-74, WEB-326: the role's triggers are listed in its form, each with its event name and its
    message, in the order roles.json holds them."""
    settings.roles_file.write_text(json.dumps({"coder": {"triggers": TRIGGERS}}))
    open_coder(settings)
    assert shown(settings) == [[t["event"], t["message"]] for t in TRIGGERS]


def test_WEB_326_a_trigger_added_in_the_form_is_saved(settings):
    """WEB-326: a trigger added in the form of a role with none, its event name and message typed in,
    is saved to the role's `triggers`."""
    open_coder(settings)
    assert shown(settings) == []
    add(settings, "a-plugin.pr.approved", "#{number} approved by {reviewer}.")
    save(settings)
    assert saved_triggers(settings) == [{"event": "a-plugin.pr.approved", "message": "#{number} approved by {reviewer}."}]


def test_WEB_326_a_triggers_event_name_and_message_changed_in_the_form_are_saved(settings):
    """WEB-326: the second trigger's event name and message changed in the form: saved so, the
    first left as it was."""
    settings.roles_file.write_text(json.dumps({"coder": {"triggers": TRIGGERS}}))
    open_coder(settings)
    unfold(settings)
    settings.fill("dialog[open] [name='triggers.1.event']", "a-plugin.pr.merged")
    settings.fill("dialog[open] [name='triggers.1.message']", "#{number} was merged.")
    save(settings)
    assert saved_triggers(settings) == [TRIGGERS[0], {"event": "a-plugin.pr.merged", "message": "#{number} was merged."}]


def test_WEB_326_a_trigger_removed_in_the_form_is_gone_once_saved(settings):
    """WEB-326: the first trigger removed in the form: the role is saved with the second alone."""
    settings.roles_file.write_text(json.dumps({"coder": {"triggers": TRIGGERS}}))
    open_coder(settings)
    removes = settings.locator(FIELD).locator("button[aria-label^='Remove'], button[title^='Remove']")
    assert removes.count() == len(TRIGGERS), "WEB-326: not a Remove button per trigger"
    removes.first.click()
    assert shown(settings) == [[TRIGGERS[1]["event"], TRIGGERS[1]["message"]]]
    save(settings)
    assert saved_triggers(settings) == [TRIGGERS[1]]


def test_WEB_326_the_event_names_every_plugins_manifest_declares_are_offered(settings):
    """WEB-326, PLG-68: a trigger's event name offers those the manifest of any plugin under plugins/
    declares, whether or not the plugin is enabled (a-plugin is not, for group work): exactly those."""
    declared = declared_events()
    assert declared, "no plugin under plugins/ declares an event (PLG-68)"
    open_coder(settings)
    add(settings, "", "m")
    offered = settings.evaluate("""() => {
      const el = document.querySelector("dialog[open] [name='triggers.0.event']");
      return el.list ? [...el.list.options].map(o => o.value) : null;
    }""")
    assert offered is not None, "WEB-326: the event name's input offers no names (it has no list)"
    assert set(offered) == declared, f"WEB-326: offered {sorted(offered)}, declared {sorted(declared)}"


def test_WEB_326_an_event_name_no_plugin_declares_is_taken_as_typed(settings):
    """WEB-326: a name no plugin declares, typed in as a trigger's event name, is saved as it is."""
    open_coder(settings)
    add(settings, "my.own.event", "Something of my own happened.")
    save(settings)
    assert saved_triggers(settings) == [TRIGGERS[1]]
