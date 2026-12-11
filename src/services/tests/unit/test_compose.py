"""src/services/poll/host/compose.py: a project's view from its parts, in their order, then each
part's tie and map filters applied to the parts before it alone (PLG-29..PLG-31)."""
import pytest

from services.poll.host import compose

PR = {"title": "pr", "url": "u1", "branch": "claude-code/20261112-09fc4c"}
TIE = 'if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end'


def part(owner, filters=(), **view):
    return {"owner": owner, "view": view, "filters": [list(f) for f in filters]}


def test_the_parts_are_laid_together_in_their_order_over_the_base():
    view = compose.compose([part("a", lists=[{"title": "A", "items": [{"title": "a", "url": "ua"}]}], notes=["n1"],
                                 live=["/tmp/live.json"], commands={"a": {"c": ["x"]}}, poll=60),
                            part("b", lists=[{"title": "B", "items": []}], run_items=[{"title": "r", "url": "ur"}],
                                 session_items=[{"title": "s", "url": "us", "run_id": "0a1b2c"}], notes=["n2"],
                                 live=[{"title": "demo", "url": "ud", "run_id": "0a1b2c"}], servers={"b": ["srv"]},
                                 on_status={"b": ["notify"]}, poll=30)],
                           base={"checkout": "/m/*-{run_id}"})
    assert view == {"checkout": "/m/*-{run_id}",
                    "lists": [{"title": "A", "items": [{"title": "a", "url": "ua"}]}, {"title": "B", "items": []}],
                    "run_items": [{"title": "r", "url": "ur"}],
                    "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
                    "live": ["/tmp/live.json", {"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
                    "notes": ["n1", "n2"], "commands": {"a": {"c": ["x"]}}, "servers": {"b": ["srv"]},
                    "on_status": {"b": ["notify"]}, "poll": 30}


def test_branches_show_only_where_a_part_lists_them_and_the_last_error_counts():
    assert "branches" not in compose.compose([part("a")]) and "branches_error" not in compose.compose([part("a")])
    view = compose.compose([part("a", branches=[{"branch": "main"}], branches_error="one"),
                            part("b", branches=[{"branch": "dev"}], branches_error="two")])
    assert view["branches"] == [{"branch": "main"}, {"branch": "dev"}] and view["branches_error"] == "two"


def test_a_tie_hands_the_items_and_branches_of_the_parts_before_it_to_their_runs():
    build = {"title": "b", "url": "ub", "branch": "x/20261112-0a1b2c"}
    view = compose.compose([part("github", lists=[{"title": "Builds", "items": [build, {"title": "i", "url": "ui"}]}],
                                 run_items=[PR], branches=[{"branch": PR["branch"]}, {"branch": "main"}]),
                            part("git-workspace", [("tie", TIE)])])
    assert view["run_items"] == [{**PR, "run_id": "09fc4c"}]
    # A section's item: tied to its run, in its section still (the page moves it); null: left be.
    assert view["lists"] == [{"title": "Builds", "items": [{**build, "run_id": "0a1b2c"}, {"title": "i", "url": "ui"}]}]
    assert view["branches"] == [{"branch": PR["branch"], "run_id": "09fc4c"}, {"branch": "main"}]


def test_a_filter_applies_to_the_parts_before_its_own_alone_in_the_parts_order():
    """A plugin's filter never touches its own items, nor those of a plugin after it; a later
    plugin's applies to what the earlier ones' filters made."""
    view = compose.compose([part("a", run_items=[{"title": "a", "url": "u"}]),
                            part("b", [("map", '.title += "-b"')], run_items=[{"title": "b", "url": "u"}]),
                            part("c", [("map", '.title += "-c"'), ("tie", ".title")], run_items=[{"title": "c", "url": "u"}])])
    assert view["run_items"] == [{"title": "a-b-c", "url": "u", "run_id": "a-b-c"},
                                 {"title": "b-c", "url": "u", "run_id": "b-c"}, {"title": "c", "url": "u"}]


def test_a_map_rewrites_section_and_run_items_but_not_branches_or_live_ones():
    view = compose.compose([part("a", lists=[{"title": "S", "items": [{"title": "s", "url": "u"}]}],
                                 run_items=[{"title": "r", "url": "u"}], branches=[{"branch": "main"}],
                                 live=[{"title": "l", "url": "u", "run_id": "0a1b2c"}]),
                            part("b", [("map", ". + {mapped: true}")])])
    assert view["lists"][0]["items"] == [{"title": "s", "url": "u", "mapped": True}]
    assert view["run_items"] == [{"title": "r", "url": "u", "mapped": True}]
    assert view["branches"] == [{"branch": "main"}] and view["live"] == [{"title": "l", "url": "u", "run_id": "0a1b2c"}]


def test_a_filter_that_fails_leaves_the_items_and_says_whose_it_was():
    items = [{"title": "a", "url": "u"}]
    view = compose.compose([part("a", run_items=items), part("b", [("tie", "(((")]), part("c", [("frob", ".")])])
    assert view["run_items"] == items
    assert view["notes"][0].startswith("b's tie filter failed: jq: ")
    assert view["notes"][1] == "c's frob filter failed: not a filter: frob '.'"


def test_the_first_parts_filters_have_nothing_to_apply_to():
    assert compose.compose([part("a", [("tie", "(((")], run_items=[{"title": "a", "url": "u"}])])["notes"] == []


def test_a_filter_that_never_ends_is_killed_and_said(monkeypatch):
    """SEC-30: jq held to FILTER_TIMEOUT."""
    monkeypatch.setattr(compose, "FILTER_TIMEOUT", 1)
    view = compose.compose([part("a", run_items=[PR]), part("b", [("map", "until(false; .)")])])
    assert view["run_items"] == [PR] and view["notes"] == ["b's map filter failed: it ran longer than 1 s"]


def test_a_filter_that_is_none_is_said_not_raised():
    view = compose.compose([part("a", run_items=[PR]), {"owner": "b", "view": {}, "filters": ["oops", ["map"]]}])
    assert view["run_items"] == [PR]
    assert view["notes"] == ["b's tie or map filter failed: not a filter: 'oops'", "b's map filter failed: not a filter: ['map']"]


def test_a_part_is_checked_against_its_shape():
    good = {"lists": [{"title": "t", "items": [{"title": "a", "url": "u"}]}], "run_items": [], "session_items": [],
            "live": ["/f", {"title": "d", "url": "u", "run_id": "0a1b2c"}], "notes": ["n"], "branches": [],
            "branches_error": "e", "commands": {"p": {"c": ["x"]}}, "servers": {"p": ["s"]}, "on_status": {"p": ["n"]},
            "filters": [["tie", "."], ["map", "."]], "poll": 60}
    assert compose.check(good, "p") is good
    for bad, why in (({"notes": [1]}, "notes not of their shape"), ({"poll": True}, "poll not of their shape"),
                     ({"servers": {"q": ["s"]}}, "declares for another plugin: q"), ({"x": 1}, "has what no part has: x"),
                     ({"commands": {"p": {"c": []}}}, "commands not of their shape"), ("x", "is str, not an object")):
        with pytest.raises(ValueError, match=why):
            compose.check(bad, "p")
