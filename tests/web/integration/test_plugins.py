"""What the web server does with plugins, its parts run together: a plugin's server started as a process of its own."""
import os

import pytest
from domain import (
    plugins,
    state,
)


def test_a_plugins_server_that_will_not_start_says_what_it_printed(tmp_path, monkeypatch):
    monkeypatch.setitem(state.described, "/proj", {"servers": {"p": [
        "sh", "-c", "echo starting; echo \"error: no such option, base $WEB_BASE\" >&2; exit 2"]}})
    monkeypatch.setattr(plugins, "servers", {})
    with pytest.raises(ValueError, match=r"p's server exited with 2: error: no such option, base /plugins/p"):
        plugins.plugin_server("p")
    run_dir = os.path.dirname(plugins.servers["p"][1])
    with pytest.raises(ValueError):  # a second try starts afresh, and clears the failed one away
        plugins.plugin_server("p")
    assert not os.path.exists(run_dir)
