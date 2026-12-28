"""Acceptance tests of REQUIREMENTS.md › Logging as a run does it, through the sandbox's run process
(acceptance/machine.py's Machine: this machine's settings, `docker` stood in for): its
refusals (LOG-03) and warnings (LOG-02, LOG-05) name their component first, and its container is
handed the run's CLAUDE_SANDBOX_LOG (LOG-13)."""
import re

import pytest

from acceptance.machine import Machine, registry  # noqa: F401  the fixture, by name

COMPONENT = r"[a-z][a-z0-9._-]*(?: [a-z][a-z0-9._-]*)*"


@pytest.fixture
def machine(sb, short_tmp, credentials_service):
    return Machine(sb, short_tmp, services=credentials_service)


def test_LOG_03_a_refused_run_says_its_component_first_and_exits_with_status_1(machine, sb):
    """LOG-03 (SET-68): the agent's directory setting names no directory: the run is refused with `❌ COMPONENT: MESSAGE`,
    the message naming what to change (the directory), and exit status 1."""
    missing = sb.tmp / "no-such-dir"
    machine.settings["agents"] = {"an-agent": {"mount": True, "dir": str(missing)}}
    machine.groups["work"] = {"agent": "an-agent"}
    done = machine.run().refused(str(missing))
    assert done.code == 1, f"LOG-03: exit {done.code}"
    refusals = done.refusal.splitlines()
    bad = [line for line in refusals if not re.match(rf"^❌ {COMPONENT}: \S", line)]
    assert not bad, "LOG-03: not `❌ COMPONENT: MESSAGE`:\n" + "\n".join(bad)


def test_LOG_02_LOG_05_a_run_that_cannot_reach_the_registry_warns_naming_its_component_first(machine, registry):  # noqa: F811
    """LOG-02, LOG-05 (SET-72): the registry does not answer within 10 s: the run warns with
    `⚠️  COMPONENT: MESSAGE` and goes on."""
    machine.profiles("an-agent", {"name": "main", "auth": "tok"})
    silent = registry(hang=True)
    done = machine.run(HTTPS_PROXY=silent.url, https_proxy=silent.url, timeout=120).ok()
    warned = [line for line in done.out.splitlines() if "⚠️" in line and "registry" in line]
    assert warned, done.out
    bad = [line for line in warned if not re.match(rf"^⚠️  {COMPONENT}: \S", line)]
    assert not bad, "LOG-02: not `⚠️  COMPONENT: MESSAGE`:\n" + "\n".join(bad)


def test_LOG_13_a_run_hands_its_container_its_CLAUDE_SANDBOX_LOG(machine):
    """LOG-13: a run with CLAUDE_SANDBOX_LOG=debug hands its container CLAUDE_SANDBOX_LOG=debug, so
    that the container-side helpers log at debug too."""
    done = machine.run(CLAUDE_SANDBOX_LOG="debug").ok()
    assert done.env.get("CLAUDE_SANDBOX_LOG") == "debug", f"LOG-13: the container's: {done.env.get('CLAUDE_SANDBOX_LOG')!r}"


def test_LOG_13_a_run_without_CLAUDE_SANDBOX_LOG_hands_its_container_none(machine):
    """LOG-13: a run without CLAUDE_SANDBOX_LOG hands its container none (debug off)."""
    done = machine.run().ok()
    assert "CLAUDE_SANDBOX_LOG" not in done.env, done.env.get("CLAUDE_SANDBOX_LOG")
