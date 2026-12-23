"""src/services/poll/host/compose.py: a project's view from its parts, in their order, then each
part's map filters applied to the parts before it alone (PLG-30, PLG-31); no tie (PLG-67)."""
import pytest

from services.poll.host import compose

PR = {"title": "pr", "url": "u1", "branch": "claude-code/20261112-09fc4c"}
TIE = 'if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end'  # what git-workspace's tie was


def part(owner, filters=(), **view):
    return {"owner": owner, "view": view, "filters": [list(f) for f in filters]}


def test_the_parts_are_laid_together_in_their_order_over_the_base():
    view = compose.compose([part("a", lists=[{"title": "A", "items": [{"title": "a", "url": "ua"}]}], notes=["n1"],
                                 commands={"a": {"c": ["x"]}}),
                            part("b", lists=[{"title": "B", "items": []}], run_items=[{"title": "r", "url": "ur"}],
                                 session_items=[{"title": "s", "url": "us", "run_id": "0a1b2c"}], notes=["n2"],
                                 live=[{"title": "demo", "url": "ud", "run_id": "0a1b2c"}], servers={"b": ["srv"]},
                                 on_status={"b": ["notify"]})],
                           base={"checkout": "/m/*-{run_id}"})
    assert view == {"checkout": "/m/*-{run_id}",
                    "lists": [{"title": "A", "items": [{"title": "a", "url": "ua"}]}, {"title": "B", "items": []}],
                    "run_items": [{"title": "r", "url": "ur"}],
                    "session_items": [{"title": "s", "url": "us", "run_id": "0a1b2c"}],
                    "live": [{"title": "demo", "url": "ud", "run_id": "0a1b2c"}],
                    "notes": ["n1", "n2"], "commands": {"a": {"c": ["x"]}}, "servers": {"b": ["srv"]},
                    "on_status": {"b": ["notify"]}}


def test_branches_show_only_where_a_part_lists_them_and_the_last_error_counts():
    assert "branches" not in compose.compose([part("a")]) and "branches_error" not in compose.compose([part("a")])
    view = compose.compose([part("a", branches=[{"branch": "main"}], branches_error="one"),
                            part("b", branches=[{"branch": "dev"}], branches_error="two")])
    assert view["branches"] == [{"branch": "main"}, {"branch": "dev"}] and view["branches_error"] == "two"


def test_a_tie_is_no_filter_and_hands_nothing_to_a_run():
    """PLG-67: a part's tie (an older catalog's) is said as a filter that failed; no item or branch gets a run_id."""
    build = {"title": "b", "url": "ub", "branch": "x/20261112-0a1b2c"}
    view = compose.compose([part("github", lists=[{"title": "Builds", "items": [build, {"title": "i", "url": "ui"}]}],
                                 run_items=[PR], branches=[{"branch": PR["branch"]}, {"branch": "main"}]),
                            part("git-workspace", [("tie", TIE)])])
    assert view["run_items"] == [PR]
    assert view["lists"] == [{"title": "Builds", "items": [build, {"title": "i", "url": "ui"}]}]
    assert view["branches"] == [{"branch": PR["branch"]}, {"branch": "main"}]
    assert view["notes"] == [f"git-workspace's tie filter failed: not a filter: tie {TIE!r}"]


def test_a_filter_applies_to_the_parts_before_its_own_alone_in_the_parts_order():
    """A plugin's filter never touches its own items, nor those of a plugin after it; a later
    plugin's applies to what the earlier ones' filters made."""
    view = compose.compose([part("a", run_items=[{"title": "a", "url": "u"}]),
                            part("b", [("map", '.title += "-b"')], run_items=[{"title": "b", "url": "u"}]),
                            part("c", [("map", '.title += "-c"'), ("map", '. + {n: .title}')], run_items=[{"title": "c", "url": "u"}])])
    assert view["run_items"] == [{"title": "a-b-c", "url": "u", "n": "a-b-c"},
                                 {"title": "b-c", "url": "u", "n": "b-c"}, {"title": "c", "url": "u"}]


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
    view = compose.compose([part("a", run_items=items), part("b", [("map", "(((")]), part("c", [("frob", ".")])])
    assert view["run_items"] == items
    assert view["notes"][0].startswith("b's map filter failed: jq: ")
    assert view["notes"][1] == "c's frob filter failed: not a filter: frob '.'"


def test_the_first_parts_filters_have_nothing_to_apply_to():
    assert compose.compose([part("a", [("map", "(((")], run_items=[{"title": "a", "url": "u"}])])["notes"] == []


def test_a_filter_that_never_ends_is_killed_and_said(monkeypatch):
    """SEC-30: jq held to FILTER_TIMEOUT."""
    monkeypatch.setattr(compose, "FILTER_TIMEOUT", 1)
    view = compose.compose([part("a", run_items=[PR]), part("b", [("map", "until(false; .)")])])
    assert view["run_items"] == [PR] and view["notes"] == ["b's map filter failed: it ran longer than 1 s"]


def test_a_filter_that_is_none_is_said_not_raised():
    view = compose.compose([part("a", run_items=[PR]), {"owner": "b", "view": {}, "filters": ["oops", ["map"]]}])
    assert view["run_items"] == [PR]
    assert view["notes"] == ["b's map filter failed: not a filter: 'oops'", "b's map filter failed: not a filter: ['map']"]


def test_a_parts_other_keys_are_kept_in_the_view_a_later_parts_over_an_earlier_s_never_the_bases():
    """PLG-23: a key no part has, and an item's other fields, kept as the source returned them."""
    part = {"run_items": [{"title": "a", "url": "u", "sha": "c0", "reviews": [{"id": 1}]}], "raw": {"k": 1}}
    assert compose.check(part, "p") is part
    view = compose.merge([part, {"raw": {"k": 2}, "checkout": "x"}, {"other": [1]}], base={"checkout": "/c"})
    assert view["raw"] == {"k": 2} and view["other"] == [1] and view["checkout"] == "/c"
    assert view["run_items"] == part["run_items"]


def test_a_part_is_checked_against_its_shape():
    good = {"lists": [{"title": "t", "items": [{"title": "a", "url": "u"}]}], "run_items": [], "session_items": [],
            "live": [{"title": "d", "url": "u", "run_id": "0a1b2c"}], "notes": ["n"], "branches": [],
            "branches_error": "e", "on_status": {"p": ["n"]}}
    assert compose.check(good, "p") is good
    for bad, why in (({"notes": [1]}, "notes not of their shape"), ({"live": ["/f"]}, "live not of their shape"),
                     ({"on_status": {"q": ["s"]}}, "declares for another plugin: q"), ({"commands": {}}, "has what no part has: commands"),
                     ({"on_status": {"p": []}}, "on_status not of their shape"), ("x", "is str, not an object")):
        with pytest.raises(ValueError, match=why):
            compose.check(bad, "p")
