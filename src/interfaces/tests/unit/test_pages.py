"""src/interfaces/driver/host/pages.py: a plugin's page commands and page servers for a run, asked for by a driver with their
names alone (SBX-22..SBX-25): the sandbox service, stood in for, has the run's job executor run them."""
import pytest

from interfaces.driver.host import config, pages
from services.interface.wire import Error


@pytest.fixture
def service(services_home, stand_in):
    """The sandbox service, stood in for: `.said` {op: its result, or an Error}; run abc123 was opened on it twice."""
    said = {}

    def answer(request):
        found = said.get(request["op"])
        return found.answer() if isinstance(found, Error) else {"ok": found}
    standing = stand_in("sandbox", answer)
    standing.said, standing.env = said, services_home.env
    for run in ("abc123-00000000", "abc123-11111111"):
        config.keep_service_run(services_home.env, "abc123", run)
    return standing


def test_a_page_command_is_asked_of_the_run_as_it_was_last_opened_and_its_json_answered(service):
    """SBX-22, SVC-83: by the plugin's and the command's names, the page's argument with it where there is one, as the driver."""
    service.said["page_command"] = [{"path": "a.py"}]
    assert pages.command("abc123", "git-workspace", "changes", env=service.env) == [{"path": "a.py"}]
    assert pages.command("abc123", "git-workspace", "diff", "a b.py", env=service.env) == [{"path": "a.py"}]
    assert [r["args"] for r in service.asked("page_command")] == [
        {"run": "abc123-11111111", "plugin": "git-workspace", "name": "changes"},
        {"run": "abc123-11111111", "plugin": "git-workspace", "name": "diff", "arg": "a b.py"}]
    assert {r["token"].partition(".")[0] for r in service.asked("page_command")} == {"driver"}


def test_a_page_server_is_the_path_of_the_socket_it_listens_on(service):
    service.said["page_server"] = {"unix": "/s/runs/abc123-11111111/pages/vs-code/socket/socket"}
    assert pages.server("abc123", "vs-code", env=service.env) == "/s/runs/abc123-11111111/pages/vs-code/socket/socket"
    assert service.asked("page_server")[0]["args"] == {"run": "abc123-11111111", "plugin": "vs-code"}


@pytest.mark.parametrize("ask", [lambda env, run: pages.command(run, "p", "c", env=env), lambda env, run: pages.server(run, "p", env=env)],
                         ids=["command", "server"])
def test_what_there_is_no_answer_of_is_failed_saying_why(service, ask):
    """A refusal or a failure of the service's in its words; a run that never was open there, asked of nobody."""
    service.said.update({op: Error("not_found", "run abc123-11111111 did not start with the plugin p") for op in ("page_command", "page_server")})
    with pytest.raises(pages.Failed, match="did not start with the plugin p"):
        ask(service.env, "abc123")
    heard = len(service.heard)
    with pytest.raises(pages.Failed, match="run def456 was never open on the services"):
        ask(service.env, "def456")
    assert len(service.heard) == heard


def test_a_deleted_runs_page_servers_are_told_by_its_run_id_and_what_failed_is_said(service):
    """SBX-25: of plugins that have one alone: none, and no service is asked; a service that fails is said, not raised."""
    service.said["page_forget"] = ["vs-code: its container could not be removed"]
    assert pages.forget("abc123", ["vs-code", "q"], env=service.env) == ["vs-code: its container could not be removed"]
    assert service.asked("page_forget")[0]["args"] == {"run_id": "abc123", "plugins": ["vs-code", "q"]}
    heard = len(service.heard)
    assert pages.forget("abc123", [], env=service.env) == [] and len(service.heard) == heard
    service.said["page_forget"] = Error("failed", "no job executor")
    assert pages.forget("abc123", ["vs-code"], env=service.env) == ["the plugins' pages: no job executor"]
