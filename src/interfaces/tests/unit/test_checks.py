"""src/interfaces/driver/host/checks.py: a value checked against its declaration. Whole files, refused as they are saved: test_settings_job.py, and
through the web UI drivers/web/tests/unit/test_projects.py and test_roles.py."""
import json

import pytest

from interfaces.driver.host import checks


@pytest.fixture
def env(tmp_path):
    return {"SANDBOX_SETTINGS_DIR": str(tmp_path)}


@pytest.mark.parametrize("spec, value", [
    ({"type": "boolean"}, True),
    ({}, "x"),
    ({"type": "path"}, "/a"),
    ({"type": "string", "pattern": "[a-z]+"}, "abc"),
    ({"type": "text"}, "x"),
    ({"type": "text"}, ["a", "b"]),
    ({"type": "integer", "min": 1, "max": 3}, 3),
    ({"type": "integer"}, -5),
    ({"type": "enum", "choices": ["a", 1]}, 1),
    ({"type": "list"}, ["a"]),
    ({"type": "list", "items": {"type": "integer"}}, [1, 2]),
    ({"type": "map"}, {"A": "x", "B": 1, "C": 1.5}),
    ({"type": "map", "choices": ["read", "write"]}, {"contents": "write", "pages": "read"}),
    ({"type": "list", "items": {"type": "role"}}, ["coder", "re.viewer"]),
    ({"type": "json"}, [{"x": None}]),
    ({"type": "object", "fields": [{"key": "a", "required": True}]}, {"a": "x", "other": 1}),
    ({"type": "object", "fields": [{"key": "kind", "default": "a"}, {"key": "b", "required": True, "when": {"kind": ["b"]}}]}, {}),
    ({"type": "enum", "choices": ["k"], "authTypes": ["api-key"]}, "k"),
])
def test_a_setting_of_its_declared_type_is_taken(env, spec, value):
    checks.check_setting(env, spec, value, ".s", {"coder": {}, "re.viewer": {}})


@pytest.mark.parametrize("spec, value, error", [
    ({}, None, ".s must not be null"),
    ({"type": "boolean"}, 1, ".s is not a valid boolean"),
    ({}, 1, ".s is not a valid string"),
    ({"type": "string", "pattern": "[a-z]+"}, "abc1", "not a valid string"),
    ({"type": "text"}, ["a", 1], "not a valid text"),
    ({"type": "integer"}, True, "not a valid integer"),
    ({"type": "integer"}, "1", "not a valid integer"),
    ({"type": "integer", "min": 1, "max": 3}, 4, "not a valid integer"),
    ({"type": "integer", "min": 1}, 0, "not a valid integer"),
    ({"type": "enum", "choices": ["a", "b"]}, "c", r"not a valid enum \(one of a, b\)"),
    ({"type": "list"}, "a", ".s must be a list"),
    ({"type": "list", "items": {"type": "integer"}}, [1, "2"], r".s\[1\] is not a valid integer"),
    ({"type": "map"}, {"A": True}, "not a valid map"),
    ({"type": "map"}, {"A": [1]}, "not a valid map"),
    ({"type": "map"}, [], "not a valid map"),
    ({"type": "map", "choices": ["read", "write"]}, {"contents": "admin"}, r"not a valid map \(each value one of read, write\)"),
    ({"type": "map", "keys": ["contents"]}, {"contents": "read", "nope": "read"}, r"\.s: no such key: nope"),
    ({"type": "role"}, "-x", "not a valid role"),
    ({"type": "role"}, 1, "not a valid role"),
    ({"type": "object"}, [], ".s must be an object"),
    ({"type": "object", "fields": [{"key": "a", "required": True}]}, {}, ".s.a is required"),
    ({"type": "object", "fields": [{"key": "a", "type": "integer"}]}, {"a": "x"}, ".s.a is not a valid integer"),
    ({"type": "enum", "choices": [], "authTypes": ["api-key"]}, "k", "no api-key called 'k' in .* \\(there: none\\)"),
])
def test_a_setting_not_of_its_declared_type_is_refused_saying_where(env, spec, value, error):
    with pytest.raises(ValueError, match=error):
        checks.check_setting(env, spec, value, ".s", {"coder": {}, "re.viewer": {}})


@pytest.mark.parametrize("field, siblings, applies", [
    ({"key": "b"}, {}, True),
    ({"key": "b", "when": {"kind": ["x"]}}, {"kind": "x"}, True),
    ({"key": "b", "when": {"kind": ["x"]}}, {"kind": "y"}, False),
    ({"key": "b", "when": {"kind": ["d"]}}, {}, True),  # the sibling's default
    ({"key": "b", "when": {"other": ["x"]}}, {}, False),
])
def test_a_field_applies_when_its_siblings_have_the_values_it_names(field, siblings, applies):
    assert checks.applies(field, siblings, [{"key": "kind", "default": "d"}, field]) is applies


def test_WEB_185_a_role_is_one_of_the_roles_file_where_none_is_being_saved(env, tmp_path):
    (tmp_path / "roles.json").write_text(json.dumps({"coder": {}}))
    checks.check_setting(env, {"type": "role"}, "coder", ".s")
    with pytest.raises(ValueError, match=rf"\.s: no role 'gone' in {tmp_path}/roles.json \(there: coder\)"):
        checks.check_setting(env, {"type": "role"}, "gone", ".s")
