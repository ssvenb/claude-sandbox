"""src/interfaces/driver/host/agents.py: an agent on this machine, asked for by a driver: each asked of the agent
service with the agent's name alone (AGS-11, AGS-12), whose jobs run it (agent_jobs.py: test_agent_jobs.py)."""
import json

import pytest

from interfaces.driver.host import agents, plugin_data
from services.interface.wire import Error


@pytest.fixture
def service(services_home, stand_in):
    """The agent service, stood in for: `.answers` {op: its result, or an Error}."""
    answers = {}

    def answer(request):
        said = answers.get(request["op"])
        return said.answer() if isinstance(said, Error) else said if request["op"] == "sign_in" else {"ok": said}
    standing = stand_in("agent", answer)
    standing.answers, standing.env = answers, services_home.env
    return standing


def asked(service) -> list:
    return [(r["op"], r["args"], who) for who, r in list(service.whose) if r["op"] != "hello"]


def test_an_agents_commands_are_the_agent_services_as_the_driver(service):
    """AGS-11: its sign-in and its code, whether it is signed in, what it suggests: asked with its name, the result
    as the service answers it."""
    service.answers.update(signed_in=True, sign_in=[{"ok": {}}, {"event": {"link": "https://example.com/x?a=1"}}, {"end": True}], sign_in_code="", suggest={"servers": ["/x"]})
    assert agents.signed_in("a", service.env) is True
    assert [*agents.sign_in("a", service.env)] == [{"link": "https://example.com/x?a=1"}]
    assert agents.sign_in_code("a", " good ", service.env) == ""
    assert agents.suggest("a", service.env) == {"servers": ["/x"]}
    assert asked(service) == [("signed_in", {"agent": "a"}, "driver"), ("sign_in", {"agent": "a"}, "driver"),
                              ("sign_in_code", {"agent": "a", "code": " good "}, "driver"), ("suggest", {"agent": "a"}, "driver")]


def test_WEB_339_a_sign_in_says_what_the_build_prints_as_it_comes_and_why_there_is_no_link(service):
    built = {"event": {"building": "Step 1"}}
    service.answers["sign_in"] = [{"ok": {}}, built, {"event": {"link": "x"}}, {"end": True}]
    assert [*agents.sign_in("a", service.env)] == [{"building": "Step 1"}, {"link": "x"}]
    for said, why in (([{"ok": {}}, built, {"error": {"kind": "failed", "message": "not built"}}], "^not built$"), ([{"ok": {}}, built, {"end": True}], "start it again")):
        service.answers["sign_in"] = said
        steps = agents.sign_in("a", service.env)
        assert next(steps) == {"building": "Step 1"}
        with pytest.raises(agents.HookFailed, match=why):
            next(steps)


def test_WEB_344_a_sign_in_that_shows_a_code_is_through_only_once_the_service_says_so(service):
    link, through = {"event": {"link": "x", "code": "AB-CD"}}, {"event": {"signed_in": "its hook failed"}}
    service.answers["sign_in"] = [{"ok": {}}, link, through, {"end": True}]
    assert [*agents.sign_in("a", service.env)] == [link["event"], through["event"]]
    for said, why in (([{"ok": {}}, link, {"error": {"kind": "failed", "message": "it left no login"}}], "^it left no login$"), ([{"ok": {}}, link, {"end": True}], "start it again")):
        service.answers["sign_in"] = said
        steps = agents.sign_in("a", service.env)
        assert next(steps) == link["event"]
        with pytest.raises(agents.HookFailed, match=why):
            next(steps)


def test_WEB_47_a_sign_in_is_used_where_a_project_group_runs_its_agent_with_no_auth_in_its_profile(monkeypatch, settings_here, shipped, tmp_path):
    """The group names a profile, one there is not, or none; each agent's manifest says whether it has a sign-in, and which."""
    for name, more in (("one", {"signIn": ["x"]}), ("two", {"signIn": ["x"], "signInCode": "shown"})):
        file = shipped / f"agents/{name}/agent.json"
        file.write_text(json.dumps({**json.loads(file.read_text()), **more}))
    env, there = {"HOME": str(tmp_path / "home"), "ENTERED_HERE": str(tmp_path / "entered")}, tmp_path / "entered/groups"
    there.mkdir(parents=True)
    profiles = [{"name": "own", "auth": "k"}, {"name": "login"}]
    (there.parent / "settings.json").write_text(json.dumps({"groups": ["g", "h"], "agents": {"one": {"profiles": profiles}, "two": {"profiles": profiles}}}))

    def used(**groups):
        for group in "gh":
            (there / f"{group}.json").write_text(json.dumps(groups.get(group, {"agent": "three"})))
        assert [(one["name"], one["code"]) for one in agents.sign_ins(env)] == [("one", "asked"), ("two", "shown")]
        return {one["name"] for one in agents.sign_ins(env) if one["used"]}
    assert used() == used(g={"agentProfile": "own"}) == set()
    assert used(g={"agentProfile": "own"}, h={"agentProfile": "login"}) == used(g={}) == {"one"}
    assert used(g={"agent": "two", "agentProfile": "gone"}) == {"two"}


def test_the_services_environment_is_the_drivers_own_where_none_is_given(service, monkeypatch):
    for name, value in service.env.items():
        monkeypatch.setenv(name, value)
    service.answers["signed_in"] = False
    assert agents.signed_in("a") is False


@pytest.mark.parametrize("code", [None, "", "  ", 7])
def test_a_sign_in_takes_a_code_and_the_service_is_not_asked_without_one(service, code):
    with pytest.raises(agents.HookFailed, match="no code"):
        agents.sign_in_code("a", code, service.env)
    assert service.heard == []


def test_a_sign_in_not_under_way_is_told_from_one_that_failed(service):
    """What a driver answers differently: a code for a sign-in that is not under way (never started, finished, or
    started again) is a NoSignIn; whatever else failed, a HookFailed with the service's words."""
    service.answers["sign_in_code"] = Error("conflict", "no sign-in under way for a")
    with pytest.raises(agents.NoSignIn, match="no sign-in under way"):
        agents.sign_in_code("a", "good", service.env)
    service.answers["sign_in_code"] = Error("failed", "Bad code")
    with pytest.raises(agents.HookFailed, match="^Bad code$") as e:
        agents.sign_in_code("a", "bad", service.env)
    assert not isinstance(e.value, agents.NoSignIn)


def test_a_sign_in_gives_what_failed_of_its_follow_up_and_logs_it(service, capsys):
    """AGT-81 (#392): the sign-in done, what failed of the follow-up is its answer, for the user's warning."""
    service.answers["sign_in_code"] = "a: the after-sign-in hook failed: no login"
    assert agents.sign_in_code("a", "good", service.env) == "a: the after-sign-in hook failed: no login"
    assert "agent a: the after-sign-in hook failed: no login; the sign-in stands" in capsys.readouterr().err


def test_an_agent_service_that_does_not_answer_is_a_hook_failed_naming_its_unit(services_home, monkeypatch):
    """SVC-08: no driver runs any of it in its place (SVC-83)."""
    from interfaces.service.host.client import Client
    monkeypatch.setattr(Client, "__init__", lambda self, service, token=None, env=None, wait=0, timeout=600.0, _real=Client.__init__:
                        _real(self, service, token, env, 0, timeout))
    with pytest.raises(agents.HookFailed, match="sudo journalctl -t claude-sandbox-agent"):
        agents.signed_in("a", services_home.env)


def test_a_refusal_is_the_interfaces_own():
    """What a driver catches: a HookFailed is a Die, and NoSignIn one of them."""
    assert issubclass(agents.NoSignIn, agents.HookFailed) and issubclass(agents.HookFailed, agents.Die)


def test_a_groups_models_are_asked_of_its_agent(service, tmp_path):
    """The service is asked with the agent the group's settings name; a group there is not, of nobody."""
    (tmp_path / "groups").mkdir()
    (tmp_path / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (tmp_path / "groups/work.json").write_text(json.dumps({"agent": "another-agent"}))
    env = {**service.env, "SANDBOX_SETTINGS_DIR": str(tmp_path)}
    service.answers["models"] = {"agent": "another-agent", "models": [{"id": "m", "name": "M"}]}
    assert agents.models("work", env) == {"agent": "another-agent", "models": [{"id": "m", "name": "M"}]}
    assert asked(service) == [("models", {"agent": "another-agent", "group": "work"}, "driver")]
    with pytest.raises(agents.Die, match="No project group 'gone'"):
        agents.models("gone", env)
    service.answers["models"] = Error("failed", "the another-agent agent takes no model")
    with pytest.raises(agents.HookFailed, match="takes no model"):
        agents.models("work", env)


@pytest.mark.parametrize("run_id", ["", "../x", "0A1B2C", "0a1b2c/..", None, "0a1b2"])
def test_only_a_run_id_is_forgotten(monkeypatch, run_id):
    """It ends up in a path the services and the hooks delete."""
    monkeypatch.setattr(plugin_data, "forget", lambda env, run: pytest.fail("a service was told"))
    with pytest.raises(agents.HookFailed, match="not a run id"):
        agents.forget_run(run_id)


def test_a_record_that_does_not_go_is_said_with_what_the_services_failed_with(monkeypatch, tmp_path):
    """A deletion cut short is taken up by the next sweep: the record is last, and its failure one more that is said."""
    monkeypatch.setattr(plugin_data, "forget", lambda env, run: ["an-agent: files owned by root"])

    def failing(env, run):
        raise agents.Die("its disk is full")
    monkeypatch.setattr(agents.kept, "remove_run", failing)
    assert agents.forget_run("0a1b2c", {"HOME": str(tmp_path)}) == ["an-agent: files owned by root", "sandbox service: its disk is full"]
