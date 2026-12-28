"""src/interfaces/driver/host/offered.py: the declared settings as a settings form offers them. The manifests of all there is, through the web UI:
drivers/web/tests/unit/test_projects.py."""
from interfaces.driver.host import offered


def there(entries, problem=""):
    return offered.Known("/s/auth.json", entries=entries, problem=problem)


def test_an_auth_setting_without_an_authentication_of_its_type_says_so():
    spec = {"key": "k", "type": "auth", "auth": ["api-key", "claude-token"], "description": "The key."}
    got = offered.setting(spec, there({"x": {"type": "github-app"}}))
    assert got["choices"] == [] and got["authTypes"] == ["api-key", "claude-token"]
    assert got["description"] == "The key. None of type api-key or claude-token in /s/auth.json yet."


def test_an_auth_setting_inside_a_list_or_an_object_is_offered_too():
    auth = {"key": "a", "type": "auth", "auth": "api-key"}
    known = there({"k": {"type": "api-key"}})
    assert offered.setting({"type": "list", "items": auth}, known)["items"]["choices"] == ["k"]
    assert offered.setting({"type": "object", "fields": [auth]}, known)["fields"][0]["choices"] == ["k"]
    assert offered.setting({"type": "string"}, known) == {"type": "string"}


def test_why_there_are_no_authentications_is_said_with_the_setting():
    got = offered.setting({"key": "k", "type": "auth", "auth": "api-key"}, there({}, "/s/auth.json: chmod 600"))
    assert got["choices"] == [] and got["description"] == "/s/auth.json: chmod 600"


def test_a_settings_scope_is_its_own_else_its_owners():
    got = offered.manifest({"scope": "group", "settings": [{"key": "a"}, {"key": "b", "scope": "role"}, {"key": "c", "scope": "nonsense"}, "odd"]}, there({}))
    assert got["scope"] == "group" and [(s["key"], s["scope"]) for s in got["settings"]] == [("a", "group"), ("b", "role"), ("c", "group")]
