"""src/interfaces/driver/host/suggest.py: a plugin's `suggest`, asked for by a driver: of the polling service (POLL-45),
whose job runs the plugin's program (agent_jobs.plugin_suggest: test_agent_jobs.py)."""
import json

import pytest

from interfaces.driver.host import suggest
from services.interface.wire import Error


def test_a_plugins_suggestions_are_the_polling_services_with_the_value_the_control_holds(services_home, stand_in):
    service = stand_in("poll", lambda request: {"ok": {"permissions": ["contents"]} if request["op"] == "suggest" else {}})
    value = {"kind": "x", "auth": "bot"}
    assert suggest.suggest("p", "work", value, services_home.env) == {"permissions": ["contents"]}
    [asked] = service.asked("suggest")
    assert (asked["args"]["plugin"], asked["args"]["group"], json.loads(asked["args"]["value"])) == ("p", "work", value)


@pytest.mark.parametrize("said", [Error("failed", "plugin 'git' suggests nothing"), Error("bad_request", "plugin 'git' suggests nothing"),
                                  Error("refused", "plugin 'git' suggests nothing")])
def test_what_the_service_refuses_or_fails_with_is_a_suggest_failed(services_home, stand_in, said):
    stand_in("poll", lambda request: said.answer() if request["op"] == "suggest" else {"ok": {}})
    with pytest.raises(suggest.SuggestFailed, match="^plugin 'git' suggests nothing$"):
        suggest.suggest("git", "work", None, services_home.env)


@pytest.mark.parametrize("name, group", [(None, "work"), ("p", None), (7, "work")])
def test_what_names_no_plugin_or_group_is_asked_of_nobody(name, group):
    with pytest.raises(suggest.SuggestFailed, match="suggests nothing"):
        suggest.suggest(name, group, None, {"HOME": "/nowhere"})
