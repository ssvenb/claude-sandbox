"""Acceptance tests of examples/spec/REQUIREMENTS.md's ORC-219: the example roles (examples/roles/*.json) that switch
the mermaid plugin on: requirements-engineer, researcher, poc-engineer and coder in the plugins of every project
group of their groupSettings (`"mermaid": {"enabled": true}`, MMD-01's per-role switch); every other
example role for no project group."""
import json

import pytest
from support.harness import REPO

ROLES = REPO / "examples/roles"
ON = ("requirements-engineer", "researcher", "poc-engineer", "coder")
OTHERS = sorted(p.stem for p in ROLES.glob("*.json") if p.stem not in ON)


def groups_of(name):
    """The role's groupSettings, as its example file has it (one role, of the file's name)."""
    path = ROLES / f"{name}.json"
    assert path.is_file(), f"there is no example role {path.name}"
    role = json.loads(path.read_text())[name]
    return role.get("groupSettings") or {}


@pytest.mark.parametrize("name", ON)
def test_ORC_219_the_role_switches_mermaid_on_in_every_project_group(name):
    """ORC-219: requirements-engineer, researcher, poc-engineer and coder: each project group of their groupSettings
    (at least one) has plugins.mermaid.enabled true."""
    groups = groups_of(name)
    assert groups, f"{name} has no project group in its groupSettings"
    off = {g: (s.get("plugins") or {}).get("mermaid") for g, s in groups.items()
           if ((s.get("plugins") or {}).get("mermaid") or {}).get("enabled") is not True}
    assert not off, f"{name} does not switch mermaid on (\"mermaid\": {{\"enabled\": true}}) in: {off}"


@pytest.mark.parametrize("name", OTHERS)
def test_ORC_219_the_other_example_roles_switch_mermaid_on_for_no_group(name):
    """ORC-219: every other example role (lead, quality-engineer, reviewer, …) switches mermaid on for no
    project group."""
    on = [g for g, s in groups_of(name).items() if ((s.get("plugins") or {}).get("mermaid") or {}).get("enabled")]
    assert not on, f"{name} switches mermaid on for {on}"
