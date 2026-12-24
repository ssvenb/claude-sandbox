"""plugins/data-mounts: it asks the sandbox service for the project's data directory (DM-01, DM-02,
SBX-09); what the service names, makes and mounts is src/services/tests/unit/test_data_dir.py's."""
import pytest
from support.harness import load


class Run:
    """A run of the plugin API that records what the hook calls; `readOnly` its setting."""

    def __init__(self, settings, answer="data/project"):
        self.settings, self.answer, self.calls = settings, answer, []

    def config(self, key, default=None):
        return self.settings.get(key.lstrip("."), default)

    def pass_data_dir(self, container_dir, read_only=False):
        self.calls.append((container_dir, read_only))
        return self.answer

    def __getattr__(self, name):
        raise AssertionError(f"data-mounts calls run.{name}")


def started(settings, answer="data/project"):
    hooks = []

    class Api:
        def on_start(self, fn):
            hooks.append(fn)
    load("plugins/data-mounts/plugin.py").register(Api())
    run = Run(settings, answer)
    [hook] = hooks
    hook(run)
    return run


@pytest.mark.parametrize("config, read_only", [({}, False), ({"readOnly": False}, False), ({"readOnly": True}, True),
                                               ({"readOnly": "true"}, True), ({"readOnly": 1}, False),
                                               ({"readOnly": 1.0}, False), ({"readOnly": "True"}, False)])
def test_data_mounts_asks_for_the_projects_data_directory_at_data(config, read_only, capsys):
    assert started(config).calls == [("/data", read_only)]
    assert capsys.readouterr().out == f"📁 data-mounts: ~/.local/share/claude-sandbox/data/project → /data ({'ro' if read_only else 'rw'})\n"


def test_data_mounts_says_so_where_the_service_names_none(capsys):
    started({}, answer=None)
    assert "the project data directory → /data (rw)" in capsys.readouterr().out
