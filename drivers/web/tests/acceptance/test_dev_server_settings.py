"""Acceptance tests of REQUIREMENTS.md's Plugins › dev-server, DEV-101: the web UI server refuses to
save a project whose `.plugins["dev-server"].port` is not a whole number from 1 to 65535 (`null`
included) or whose `.demoSetup` is not a list of strings, naming the setting. Through the server's
HTTP API (PUT /api/projects/<name>/config), as the project settings form saves it."""
import json

import pytest

SETTING = '.plugins["dev-server"]'
COMMAND = "npm run dev -- --host 0.0.0.0 --port 5173"


@pytest.fixture
def saving(ui):
    """save(dev_server): PUT the project's configuration with these dev-server settings: (status, said)."""
    file = ui.tmp / ".config/claude-sandbox/projects/proj.json"
    base = json.loads(file.read_text())

    def save(settings):
        config = {**base, "plugins": {**base.get("plugins", {}), "dev-server": settings}}
        got = ui("/api/projects/proj/config", json.dumps(config).encode(), "PUT")
        said = got.read().decode()
        try:  # the error's own words, not their JSON escaping
            said = json.dumps(json.loads(said), ensure_ascii=False).replace('\\"', '"')
        except ValueError:
            pass
        return got.status, said
    save.file = file
    return save


@pytest.mark.parametrize("port", [None, 0, 65536, 99999, -1, "5173", 5173.5, True, [5173]],
                         ids=["null", "0", "65536", "99999", "-1", "string", "fraction", "true", "list"])
def test_DEV_101_a_port_that_is_not_a_whole_number_from_1_to_65535_is_not_saved(saving, port):
    """DEV-101: port null, out of 1..65535, a string, a fraction, true or a list: refused, naming
    .plugins["dev-server"].port, the project's file as it was."""
    before = saving.file.read_text()
    status, said = saving({"command": COMMAND, "port": port})
    assert status == 400, (status, said[:300])
    assert f"{SETTING}.port" in said, said[:300]
    assert saving.file.read_text() == before  # nothing saved


@pytest.mark.parametrize("setup", ["make creds", [1], [["make", "creds"]], {"0": "make creds"}, None, ["ok", None]],
                         ids=["string", "number", "list", "object", "null", "list-with-null"])
def test_DEV_101_a_demo_setup_that_is_not_a_list_of_strings_is_not_saved(saving, setup):
    """DEV-101: demoSetup a string, a list holding a number, a list, null, or an object: refused,
    naming .plugins["dev-server"].demoSetup, the project's file as it was."""
    before = saving.file.read_text()
    status, said = saving({"command": COMMAND, "port": 5173, "demoSetup": setup})
    assert status == 400, (status, said[:300])
    assert f"{SETTING}.demoSetup" in said, said[:300]
    assert saving.file.read_text() == before  # nothing saved


@pytest.mark.parametrize("settings", [
    {"command": COMMAND, "port": 1},
    {"command": COMMAND, "port": 65535, "demoSetup": []},
    {"command": COMMAND, "port": 5173, "demoSetup": ["make creds", "npm ci"]},
    {"command": COMMAND},
], ids=["port-1", "port-65535-no-setup", "setup", "no-port"])
def test_DEV_101_a_port_and_demo_setup_of_the_right_kind_are_saved(saving, settings):
    """DEV-101's other side: a port from 1 to 65535 (or none) and a list of strings are saved as given."""
    status, said = saving(settings)
    assert status == 200, said[:300]
    assert json.loads(saving.file.read_text())["plugins"]["dev-server"] == settings
