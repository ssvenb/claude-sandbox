"""tests/support/plugins.py: the `hosted` fixture's stages."""
import time

from support import plugins as support_plugins

PASSES_A_SOCKET = "def register(api):\n    api.on_start(lambda run: run.pass_socket('s', '/run/s'))\n"


def test_hosted_ends_its_stages_the_last_first_on_the_daemons_the_first_started(sb):
    """The first stage starts the sandbox service's daemon, the second uses it; ended the first first,
    the second's close would wait SVC-08's 10 s on a daemon stopped already."""
    root = sb.tmp / "plugins"
    (root / "p").mkdir(parents=True)
    (root / "p/plugin.json").write_text("{}")
    (root / "p/plugin.py").write_text(PASSES_A_SOCKET)
    sb.roots(plugins_dir=root)
    fixture = support_plugins.hosted.__wrapped__(sb)
    run = next(fixture)
    first, second = run("p"), run("p", RUN_ID="def456")  # a run of its own: one is held open once (SVC-77)
    assert first.credentials.sandbox.daemon is not None and second.credentials.sandbox.daemon is None
    began = time.monotonic()
    next(fixture, None)
    assert time.monotonic() - began < 5
