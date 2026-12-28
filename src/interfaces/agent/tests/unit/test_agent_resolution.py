"""src/interfaces/agent/host/agents.py: which agent runs, its manifest, its version."""
import json

import pytest
from support.harness import driver
from support.standins import AGENTS, AN_AGENT

from interfaces.agent.host import agents

# --- agents (src/interfaces/agent/host/agents.py) ----------------------------------------------------------

def agent(sb, **env):
    try:
        return agents.resolve_agent(sb._env(env))
    except driver.Die as e:
        return f"❌ {e}"


def test_the_agent_is_the_one_that_the_environment_names_and_none_by_itself(sb):
    found = agent(sb)
    assert (found.name, found.dir) == (AN_AGENT, AGENTS / AN_AGENT)
    assert "Invalid AGENT ''" in agent(sb, AGENT=None)  # which of them a group without one runs is the sandbox's setting, laid in before


@pytest.mark.parametrize("name, message", [
    ("Bad_Name", "Invalid AGENT 'Bad_Name' (expected lowercase letters, digits and dashes). Available: an-agent another-agent"),
    ("nope", "Unknown agent 'nope'. Available: an-agent another-agent"),
])
def test_agent_must_exist(sb, name, message):
    assert message in agent(sb, AGENT=name)


def test_malformed_agent_manifest(sb):
    (sb.tmp / "agents/broken").mkdir(parents=True)
    (sb.tmp / "agents/broken/agent.json").write_text("{")
    sb.roots(agents_dir=sb.tmp / "agents")
    assert "Malformed manifest" in agent(sb, AGENT="broken")


@pytest.fixture
def registry(monkeypatch):
    """The npm registry, answering `version` (None: unreachable); the packages asked about."""
    asked = []

    def answer(version):
        def latest(package):
            asked.append(package)
            return version or ""
        monkeypatch.setattr(agents, "latest_version", latest)
    answer.asked = asked
    return answer


def test_a_pinned_version_is_kept(sb, registry, capsys):
    registry("9.9.9")
    assert agents.resolve_version(agent(sb), {"AGENT_VERSION": "1.2.3"}) == "1.2.3"
    assert registry.asked == [] and "@example/an-agent@1.2.3 (pinned)" in capsys.readouterr().out


def test_latest_version_comes_from_the_npm_registry(sb, registry, capsys):
    registry("9.9.9")
    assert agents.resolve_version(agent(sb), {}) == "9.9.9"
    assert registry.asked == ["@example/an-agent"] and "(latest)" in capsys.readouterr().out


def test_an_unreachable_registry_keeps_the_image_version(sb, registry, capsys):
    registry(None)
    assert agents.resolve_version(agent(sb), {}) == ""
    assert "⚠️  an-agent: could not reach the npm registry" in capsys.readouterr().err  # LOG-02


def test_agent_without_npm_package_skips_version_lookup(sb, registry, capsys):
    (sb.tmp / "agents/plain").mkdir(parents=True)
    (sb.tmp / "agents/plain/agent.json").write_text("{}")
    registry("9.9.9")
    sb.roots(agents_dir=sb.tmp / "agents")
    assert agents.resolve_version(agent(sb, AGENT="plain"), {}) == ""
    assert registry.asked == [] and capsys.readouterr().out == ""
    # No agent.py: no host hooks, nothing handed the sandbox, nothing said (AGT-74).
    run = sb.agent(AGENT="plain").ok()
    assert (run.out, run.spec) == ("", [])


def test_the_latest_version_is_asked_of_the_registry_and_nothing_on_any_failure(monkeypatch):
    import io

    asked = []

    def urlopen(url, timeout):
        asked.append((url, timeout))
        if "down" in url:
            raise OSError("unreachable")
        return io.BytesIO(json.dumps({"version": " 2.0.1 \n"} if "up" in url else {}).encode())
    monkeypatch.setattr(agents.urllib.request, "urlopen", urlopen)
    assert [agents.latest_version(p) for p in ("@a/up", "@a/down", "@a/none")] == ["2.0.1", "", ""]
    assert asked[0] == ("https://registry.npmjs.org/@a/up/latest", 10)
