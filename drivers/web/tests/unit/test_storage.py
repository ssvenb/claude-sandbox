"""drivers/web/infra/storage.py: a JSON file replaced in one step."""
import json

import pytest
from infra import storage


def test_a_new_file_is_written_with_its_folders_and_readable_by_all(tmp_path):
    path = tmp_path / "a/b.json"
    storage.write_json(path, {"x": [1]})
    assert path.read_text() == '{\n  "x": [\n    1\n  ]\n}\n' and path.stat().st_mode & 0o777 == 0o644


def test_a_file_replaced_keeps_its_mode_unless_given_one(tmp_path):
    path = tmp_path / "b.json"
    path.write_text("{}")
    path.chmod(0o640)
    storage.write_json(path, 1)
    assert json.loads(path.read_text()) == 1 and path.stat().st_mode & 0o777 == 0o640
    storage.write_json(path, 2, 0o600)
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_write_that_fails_leaves_the_file_and_nothing_else(tmp_path):
    (tmp_path / "config").mkdir()
    path = tmp_path / "config/b.json"
    path.write_text("{}")
    with pytest.raises(TypeError):
        storage.write_json(path, {"x": object()})
    assert path.read_text() == "{}" and list(path.parent.iterdir()) == [path]
