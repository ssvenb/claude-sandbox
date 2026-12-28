"""That a demo is reached through the web UI server as the dev-server plugin lists it (REQUIREMENTS.md: DEV-59, DEV-61, WEB-330, WEB-249): two of the web driver's tests of it (test_demos.py, there with a plugin
of the tests' own), with that plugin's own hook and source behind them."""
import os

import pytest
from support.harness import load

from acceptance.services import DATA, ask, data_daemon, open_run

its = load("drivers/web/tests/acceptance/test_demos.py")
the_plugins_demo = load("tests/real/acceptance/pages/the_plugins_demo.py")
home, server_as_it_is, server, session, loopback = its.home, its.server_as_it_is, its.server, its.session, its.loopback
pytestmark = its.pytestmark


@pytest.fixture
def listing(home):  # noqa: F811
    data = data_daemon(home, {**os.environ, "HOME": str(home), "PATH": os.environ["PATH"]})
    kept = {}

    def said(s, op, **args):
        got = ask(home, op, {"scope": "run", **args}, f"plugin:dev-server@{s.running.service_run}")
        assert "ok" in got, f"DATA-09: {op}: {got}"

    class Listing:
        root, plugin = None, "dev-server"

        @staticmethod
        def show(s):
            opened = open_run(home, s.running.service_run, {"HOME": str(home), "PATH": os.environ["PATH"]}, DATA)
            assert "ok" in opened, f"open_run: {opened}"
            kept[s.run_id] = the_plugins_demo.listed(s.run_id, s.demo.port)
            for key, text in kept[s.run_id].items():
                said(s, "put", key=key, data=text)

        @staticmethod
        def over(s):
            """The demo's item gone, as the plugin takes it away (DEV-61)."""
            for key in kept[s.run_id]:
                said(s, "remove", key=key)
    yield Listing
    if data is not None:
        data.stop()


test_WEB_330_DEV_59_a_live_demo_is_reached_by_its_name = its.test_WEB_330_WEB_24_a_live_demo_is_reached_by_its_name_under_each_name_of_the_servers
test_WEB_249_DEV_61_a_demo_that_has_ended_is_answered_502 = its.test_WEB_249_SEC_112_a_demo_that_has_ended_is_answered_502
