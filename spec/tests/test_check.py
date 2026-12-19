"""The requirements' model check (spec/check.py): SPEC-01..SPEC-39 and SPEC-41..SPEC-45, on small models of their own, and the
installer's, sessions', image build's, configuration's, agent settings', polling model's, tokens',
upstream-proxy's, agents', chat bridge's, orchestrator's, example roles', gcp-vm's, web UI access's, the web UI sessions', the web UI settings', dev-server's, the workspace plugins' and the small plugins' models on the repository's REQUIREMENTS.md and SECURITY.md."""
import importlib.util
import os
import re
import shutil
import stat
import sys
from pathlib import Path

import pytest

SPEC = Path(__file__).resolve().parent.parent
REPO = SPEC.parent
_spec = importlib.util.spec_from_file_location("spec_check", SPEC / "check.py")
check = importlib.util.module_from_spec(_spec)
sys.modules["spec_check"] = check
_spec.loader.exec_module(check)
# The pinned solver: the z3-solver wheel's binary, in the environment that runs this (uv's spec group).
Z3 = shutil.which("z3") or str(Path(sys.executable).parent / "z3")

DOC = """# Requirements

## Area

### Part

- **AA-01** When `a`, the thing shall do x.
- **AA-02** When b, the thing shall do y.
- **AA-03** The thing shall keep this block:

```json
{ "k": 1 }
```

  Note: not part of AA-03.
- **AA-04** A standalone fact.
"""


def ref(rid, root):
    reqs = {}
    for doc in check.DOCS:
        for r in check.requirements(doc, (root / check.DOCS_DIR / doc).read_text())[0]:
            reqs[r.id] = r
    return f"{rid}@{reqs[rid].hash}"


def run(tmp_path, capsys, model, doc=DOC, *args):
    """The check on a model of DOC's Area › Part: its status, stdout and stderr. In the model,
    {AA-01} stands for AA-01's reference."""
    (tmp_path / "spec").mkdir(exist_ok=True)
    (tmp_path / "spec/REQUIREMENTS.md").write_text(doc)
    (tmp_path / "spec/SECURITY.md").write_text("# Security\n")
    model = re.sub(r"\{([A-Z]+-\d+)\}", lambda m: ref(m.group(1), tmp_path), model)
    (tmp_path / "m.smt2").write_text(model)
    status = check.main(["--root", str(tmp_path), "--z3", Z3, *args, str(tmp_path / "m.smt2")])
    out = capsys.readouterr()
    return status, out.out, out.err


HEAD = """(sections "REQUIREMENTS.md: Area › Part")
(declare-const a Bool)
(declare-const b Bool)
(outcome x (yes no) false)
(not-modelled {AA-03} "a standalone fact, cannot conflict")
(not-modelled {AA-04} "a standalone fact, cannot conflict")
"""


# --- SPEC-01..SPEC-05: text, hash, reference --------------------------------------------------------------

def test_spec_01_a_requirements_text_is_its_bullet_line_and_a_code_block_right_after_it_without_its_note():
    found, headings = check.requirements("REQUIREMENTS.md", DOC)
    by = {r.id: r for r in found}
    assert by["AA-01"].text == "When `a`, the thing shall do x."
    assert check.normalize(by["AA-03"].text) == 'The thing shall keep this block: { "k": 1 }'
    assert "Note" not in by["AA-03"].text
    assert by["AA-01"].section == "Area › Part" and {"Area", "Area › Part"} <= headings


def test_spec_01_a_code_block_after_text_between_is_not_the_requirements():
    found, _ = check.requirements("R.md", "## A\n\n- **AA-01** x.\n\nprose\n\n```\nblock\n```\n")
    assert found[0].text == "x."


def test_spec_02_normalized_text_is_nfc_with_whitespace_runs_one_space_and_markup_kept():
    assert check.normalize("  á\n\t `b`  *c*  ") == "á `b` *c*"
    assert check.digest("a `b`") != check.digest("a b")  # markup alone changes the hash
    assert check.digest("a\n  b") == check.digest("a b")


def test_spec_03_the_hash_is_the_first_12_hex_digits_of_the_sha256_of_the_normalized_text():
    import hashlib
    assert check.digest(" When x,  y. ") == hashlib.sha256(b"When x, y.").hexdigest()[:12]
    assert re.fullmatch(r"[0-9a-f]{12}", check.digest("x"))


def test_spec_05_a_reference_not_of_the_form_id_at_hash_fails_naming_file_and_line(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause AA-01 a (x yes))\n(clause {AA-02} b (x yes))\n")
    assert status == 1 and "m.smt2:7: AA-01 is no reference of the form ID@HASH (SPEC-05)" in err


def test_spec_04_the_hash_command_gives_each_requirements_reference(tmp_path, capsys):
    (tmp_path / "spec").mkdir(exist_ok=True)
    (tmp_path / "spec/REQUIREMENTS.md").write_text(DOC)
    (tmp_path / "spec/SECURITY.md").write_text("")
    assert check.main(["--root", str(tmp_path), "--hash", "AA-01"]) == 0
    assert capsys.readouterr().out.strip() == f"AA-01@{check.digest('When `a`, the thing shall do x.')}"


# --- SPEC-06..SPEC-11, SPEC-23..SPEC-25: models, sections, CI, limits --------------------------------------

def test_spec_06_a_model_in_step_with_its_text_and_free_of_findings_passes(tmp_path, capsys):
    model = HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} (and b (not a)) (x no))\n"
    status, out, err = run(tmp_path, capsys, model)
    assert status == 0, err
    assert "m.smt2: 2 clauses, 2 not modelled, 1 outcomes: passed" in out


def test_spec_08_a_heading_the_file_does_not_have_fails_naming_it(tmp_path, capsys):
    model = HEAD.replace('"REQUIREMENTS.md: Area › Part"', '"REQUIREMENTS.md: Area › Part" "SECURITY.md: Nowhere"')
    status, _, err = run(tmp_path, capsys, model + "(clause {AA-01} a (x yes))\n(clause {AA-02} (and b (not a)) (x no))\n")
    assert status == 1 and "SECURITY.md: Nowhere: no such heading (SPEC-08)" in err


def test_spec_09_the_installers_model_names_the_installer_sections():
    m, errors = check.read_model(SPEC / "models/installer/installer.smt2", "installer.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Installation and running › install-host.sh",
        "REQUIREMENTS.md: Installation and running › install.sh",
        "REQUIREMENTS.md: Installation and running › Drivers",
        "REQUIREMENTS.md: Installation and running › Drivers › Systemd units",
        "REQUIREMENTS.md: Installation and running › The host services' environment",
        "REQUIREMENTS.md: Installation and running › Docker's build cache",
        "SECURITY.md: Installation and running › The host services' environment",
        "SECURITY.md: Installation and running › install-host.sh",
        "SECURITY.md: Installation and running › install.sh",
    ]


def test_spec_26_the_sessions_model_names_the_sessions_and_host_prerequisites_sections():
    m, errors = check.read_model(SPEC / "models/sessions/sessions.smt2", "sessions.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Installation and running › Sessions",
        "REQUIREMENTS.md: Installation and running › Host prerequisites",
    ]


def test_spec_27_the_image_builds_model_names_the_image_build_section():
    m, errors = check.read_model(SPEC / "models/image/image.smt2", "image.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == ["REQUIREMENTS.md: Installation and running › Image build"]


def test_spec_28_the_configurations_model_names_the_configuration_sections():
    m, errors = check.read_model(SPEC / "models/configuration/configuration.smt2", "configuration.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Configuration › Project file",
        "REQUIREMENTS.md: Configuration › Plugin access to configuration",
        "REQUIREMENTS.md: Settings › Target branch",
        "REQUIREMENTS.md: Settings › Run branch",
        "REQUIREMENTS.md: Settings › Plugin settings",
        "REQUIREMENTS.md: Settings › Environment",
        "REQUIREMENTS.md: Plugins › Enabling plugins",
        "REQUIREMENTS.md: Plugins › permissions",
        "SECURITY.md: Plugins › permissions",
    ]


def test_spec_29_the_agent_settings_model_names_the_agent_settings_sections():
    m, errors = check.read_model(SPEC / "models/agent-settings/agent-settings.smt2", "agent-settings.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Settings › Sandbox and agent settings",
        "REQUIREMENTS.md: Settings › Agent profiles",
        "REQUIREMENTS.md: Settings › Model and reasoning effort",
        "REQUIREMENTS.md: Settings › Mounts and ownership",
        "SECURITY.md: Settings › Sandbox and agent settings",
    ]


def test_spec_31_the_polling_model_names_the_mirror_polling_service_and_plugin_interface_sections():
    m, errors = check.read_model(SPEC / "models/polling/polling.smt2", "polling.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Workspace mirror",
        "REQUIREMENTS.md: Polling service",
        "REQUIREMENTS.md: Plugins › The plugin interface",
        "REQUIREMENTS.md: Plugins › The plugin interface › The provider interface",
        "REQUIREMENTS.md: Plugins › The plugin interface › No bash host side",
        "SECURITY.md: Polling service",
    ]


def test_spec_32_the_tokens_model_names_the_token_interface_token_auth_and_github_sections():
    m, errors = check.read_model(SPEC / "models/tokens/tokens.smt2", "tokens.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Plugins › The plugin interface › The token interface",
        "REQUIREMENTS.md: Plugins › token-auth",
        "REQUIREMENTS.md: Plugins › token-auth › Choosing a role's GitHub permissions",
        "REQUIREMENTS.md: Plugins › github",
        "SECURITY.md: Plugins › token-auth",
        "SECURITY.md: Plugins › github",
    ]


def test_spec_33_the_upstream_proxys_model_names_the_upstream_proxy_sections():
    m, errors = check.read_model(SPEC / "models/upstream-proxy/upstream-proxy.smt2", "upstream-proxy.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Plugins › upstream-proxy",
        "SECURITY.md: Plugins › upstream-proxy",
    ]


def test_spec_34_the_agents_model_names_the_agents_sections():
    m, errors = check.read_model(SPEC / "models/agents/agents.smt2", "agents.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Agents",
        "REQUIREMENTS.md: Agents › The agent interface",
        "REQUIREMENTS.md: Agents › claude",
        "REQUIREMENTS.md: Agents › claude › MCP servers",
        "REQUIREMENTS.md: Agents › copilot",
        "REQUIREMENTS.md: Agents › deepseek",
        "SECURITY.md: Agents › copilot",
        "SECURITY.md: Agents › deepseek",
    ]


def test_spec_35_the_chat_bridges_model_names_the_chat_bridge_section():
    m, errors = check.read_model(SPEC / "models/chat-bridge/chat-bridge.smt2", "chat-bridge.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Agents › claude › Chat bridge",
    ]


def test_spec_36_the_orchestrators_model_names_the_orchestrator_sections():
    m, errors = check.read_model(SPEC / "models/orchestrator/orchestrator.smt2", "orchestrator.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Plugins › orchestrator",
        "REQUIREMENTS.md: Plugins › orchestrator › Orchestrator runs",
        "REQUIREMENTS.md: Plugins › orchestrator › Tools",
        "REQUIREMENTS.md: Plugins › orchestrator › Delegation service",
        "REQUIREMENTS.md: Plugins › orchestrator › Sessions it starts",
        "SECURITY.md: Plugins › orchestrator",
    ]


def test_spec_37_the_example_roles_model_names_the_example_roles_section():
    m, errors = check.read_model(SPEC / "models/example-roles/example-roles.smt2", "example-roles.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Plugins › orchestrator › Example roles",
    ]


def test_spec_38_the_gcp_vm_model_names_the_gcp_vm_sections():
    m, errors = check.read_model(SPEC / "models/gcp-vm/gcp-vm.smt2", "gcp-vm.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Plugins › gcp-vm",
        "REQUIREMENTS.md: Plugins › gcp-vm › VM and agent tools",
        "REQUIREMENTS.md: Plugins › gcp-vm › Broker",
        "REQUIREMENTS.md: Plugins › gcp-vm › Zones",
        "REQUIREMENTS.md: Plugins › gcp-vm › Web UI",
        "REQUIREMENTS.md: Plugins › gcp-vm › SSH",
        "REQUIREMENTS.md: Plugins › gcp-vm › VM lifetime",
        "REQUIREMENTS.md: Plugins › gcp-vm › VM service account",
        "REQUIREMENTS.md: Plugins › gcp-vm › Setup and required permissions",
        "SECURITY.md: Plugins › gcp-vm",
    ]


def test_spec_39_the_web_access_model_names_the_web_ui_access_sections():
    m, errors = check.read_model(SPEC / "models/web-access/web-access.smt2", "web-access.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Web UI › Installation and launch",
        "REQUIREMENTS.md: Web UI › Google sign-in",
        "REQUIREMENTS.md: Web UI › Demo servers behind sign-in",
        "REQUIREMENTS.md: Web UI › Claude sign-in state",
        "REQUIREMENTS.md: Web UI › VS Code",
        "REQUIREMENTS.md: Web UI › Development server",
        "SECURITY.md: Web UI › Installation and launch",
        "SECURITY.md: Web UI › Network exposure",
        "SECURITY.md: Web UI › Google sign-in",
        "SECURITY.md: Web UI › Demo servers behind sign-in",
        "SECURITY.md: Web UI › VS Code",
        "SECURITY.md: Web UI › Development server",
    ]


def test_spec_41_the_web_sessions_model_names_the_web_ui_sessions_sections():
    m, errors = check.read_model(SPEC / "models/web-sessions/web-sessions.smt2", "web-sessions.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Web UI › Dashboard: starting a session",
        "REQUIREMENTS.md: Web UI › Dashboard: running sessions and projects",
        "REQUIREMENTS.md: Web UI › Dashboard: plugin-provided project content",
        "REQUIREMENTS.md: Web UI › Session chat",
        "REQUIREMENTS.md: Web UI › Session start-up",
        "REQUIREMENTS.md: Web UI › Side chats",
        "REQUIREMENTS.md: Web UI › Layout and appearance",
        "REQUIREMENTS.md: Web UI › Session lifecycle",
    ]


def test_spec_42_the_web_settings_model_names_the_web_ui_settings_sections():
    m, errors = check.read_model(SPEC / "models/web-settings/web-settings.smt2", "web-settings.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Web UI › Project settings form",
        "REQUIREMENTS.md: Web UI › Settings menu",
        "REQUIREMENTS.md: Web UI › Settings menu › General",
        "REQUIREMENTS.md: Web UI › Settings menu › Projects",
        "REQUIREMENTS.md: Web UI › Settings menu › Agents",
        "REQUIREMENTS.md: Web UI › Settings menu › Roles",
        "SECURITY.md: Web UI › Settings menu › Roles",
    ]


def test_spec_43_the_dev_server_model_names_the_dev_server_sections():
    m, errors = check.read_model(SPEC / "models/dev-server/dev-server.smt2", "dev-server.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Plugins › dev-server",
        "REQUIREMENTS.md: Plugins › dev-server › In the sandbox",
        "REQUIREMENTS.md: Plugins › dev-server › The demo container",
        "REQUIREMENTS.md: Plugins › dev-server › Which roles get a demo",
        "REQUIREMENTS.md: Plugins › dev-server › One demo per branch",
        "REQUIREMENTS.md: Plugins › dev-server › Host access",
        "SECURITY.md: Plugins › dev-server",
    ]


def test_spec_44_the_workspace_model_names_the_workspace_plugins_sections():
    m, errors = check.read_model(SPEC / "models/workspace/workspace.smt2", "workspace.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Plugins › git-workspace",
        "REQUIREMENTS.md: Plugins › vs-code",
        "REQUIREMENTS.md: Plugins › project-setup",
    ]


def test_spec_45_the_small_plugins_model_names_the_small_plugins_sections():
    m, errors = check.read_model(SPEC / "models/small-plugins/small-plugins.smt2", "small-plugins.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Plugins › ca-certs",
        "REQUIREMENTS.md: Plugins › vpn",
        "REQUIREMENTS.md: Plugins › vpn › NetBird",
        "REQUIREMENTS.md: Plugins › vpn › AnyConnect",
        "REQUIREMENTS.md: Plugins › agent-status",
        "REQUIREMENTS.md: Plugins › data-mounts",
        "REQUIREMENTS.md: Plugins › virtualization",
        "SECURITY.md: Plugins › vpn",
        "SECURITY.md: Plugins › virtualization",
    ]


def test_spec_30_the_authentications_model_names_the_authentications_sections():
    m, errors = check.read_model(SPEC / "models/authentications/authentications.smt2", "authentications.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == [
        "REQUIREMENTS.md: Authentications › The authentication file",
        "REQUIREMENTS.md: Authentications › Authentication types",
        "REQUIREMENTS.md: Authentications › Authentication settings",
        "SECURITY.md: Authentications › The authentication file",
        "SECURITY.md: Authentications › Authentication types",
    ]


def test_spec_47_the_ci_model_names_the_tests_in_ci_section():
    m, errors = check.read_model(SPEC / "models/ci/ci.smt2", "ci.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == ["REQUIREMENTS.md: Tests in CI"]


def test_spec_10_11_ci_runs_the_check_on_exactly_the_requirements_the_models_its_code_and_its_workflow():
    workflow = (REPO / ".github/workflows/tests.yml").read_text()
    spec = workflow[workflow.index("            spec:\n"):]
    spec = re.match(r"            spec:\n(?:              - .*\n)*", spec).group(0)
    assert re.findall(r"- (\S+)", spec) == ["spec/**", "pyproject.toml", "uv.lock", ".github/workflows/tests.yml"]
    job = workflow[workflow.index("\n  spec:\n"):]
    job = job[:job.index("\n\n  ", 1)] if "\n\n  " in job[1:] else job
    assert "needs: changes" in job and "if: needs.changes.outputs.spec == 'true'" in job
    assert "spec: ${{ steps.push.outputs.spec || !github.event.pull_request.draft && steps.filter.outputs.spec || '' }}" in workflow  # a push's changes, no draft
    assert "spec/check.py" in job and "pytest -q -rs spec" in job  # a failing check fails the job (SPEC-11)
    assert "continue-on-error" not in job


def fake_z3(tmp_path, body):
    z3 = tmp_path / "fake-z3"
    z3.write_text(f"#!/bin/sh\ncat >/dev/null\n{body}\n")
    z3.chmod(z3.stat().st_mode | stat.S_IXUSR)
    return str(z3)


def test_spec_23_a_query_the_solver_does_not_answer_in_time_is_stopped_and_fails_naming_its_ids(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n",
                         DOC, "--z3", fake_z3(tmp_path, "sleep 5"), "--query-seconds", "0.5")
    assert status == 1
    assert "the solver did not answer the query of AA-01 within 0.5 s: stopped (SPEC-23)" in err


def test_spec_24_unknown_fails_naming_the_querys_ids_and_the_solvers_reason(tmp_path, capsys):
    z3 = fake_z3(tmp_path, 'echo unknown; echo \'(:reason-unknown "incomplete quantifiers")\'')
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n",
                         DOC, "--z3", z3)
    assert status == 1
    assert 'unknown on the query of AA-01: (:reason-unknown "incomplete quantifiers") (SPEC-24)' in err


def test_spec_25_a_check_running_longer_than_its_limit_stops_and_fails(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n",
                         DOC, "--z3", fake_z3(tmp_path, "sleep 5"), "--total-seconds", "0.5")
    assert status == 1 and "ran longer than 0.5 s: stopped (SPEC-25)" in err


def test_spec_23_25_the_limits_are_60_seconds_a_query_and_10_minutes_in_all():
    assert check.QUERY_SECONDS == 60 and check.TOTAL_SECONDS == 600


# --- SPEC-12..SPEC-16: model and text in step -------------------------------------------------------------

def test_spec_12_a_reference_to_no_requirement_fails_naming_it(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n"
                         "(not-modelled ZZ-09@0123456789ab \"gone\")\n")
    assert status == 1 and "ZZ-09@0123456789ab: no requirement in REQUIREMENTS.md or SECURITY.md has the ID ZZ-09 (SPEC-12)" in err


def test_spec_13_a_stale_hash_fails_naming_the_id_and_both_hashes(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause AA-01@0123456789ab a (x yes))\n(clause {AA-02} b (x yes))\n")
    now = check.digest("When `a`, the thing shall do x.")
    assert status == 1 and f"AA-01: the reference's hash 0123456789ab is not its text's {now} (SPEC-13)" in err


def test_spec_14_a_requirement_of_a_modelled_section_with_neither_clause_nor_mark_fails(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n")
    assert status == 1 and "AA-02 is in a modelled section but has neither a clause nor a not-modelled mark (SPEC-14)" in err


def test_spec_15_a_mark_with_no_reason_fails_naming_the_id(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(not-modelled {AA-02})\n")
    assert status == 1 and re.search(r"the mark leaving AA-02@\w+ out of the model gives no reason", err)
    status, _, err = run(tmp_path, capsys, HEAD + '(clause {AA-01} a (x yes))\n(not-modelled {AA-02} "  ")\n')
    assert status == 1 and "AA-02" in err and "gives no reason" in err


def test_spec_16_a_requirement_with_a_clause_and_a_mark_fails_naming_it(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n"
                         '(not-modelled {AA-01} "both")\n')
    assert status == 1 and "AA-01 has both a clause and a not-modelled mark (SPEC-16)" in err


# --- SPEC-17..SPEC-22: what the check finds ---------------------------------------------------------------

def test_spec_17_two_clauses_demanding_different_values_in_one_situation_fail_with_ids_outcome_values_and_situation(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x no))\n")
    assert status == 1
    assert "contradiction: AA-01 demands x=yes and AA-02 demands x=no, both in the situation: a=true, b=true (SPEC-17)" in err


def test_spec_17_clauses_that_never_apply_together_do_not_contradict(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(assert (not (and a b)))\n(clause {AA-01} a (x yes))\n(clause {AA-02} b (x no))\n")
    assert status == 0, err


def test_spec_18_a_clause_no_situation_satisfies_fails_naming_it(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(assert (not b))\n(clause {AA-01} a (x yes))\n(clause {AA-02} b (x no))\n")
    assert status == 1 and "AA-02: no situation the model allows satisfies its condition (SPEC-18)" in err
    assert "redundancy" not in err  # an unreachable clause is said once


def test_spec_19_an_outcome_to_be_decided_where_no_clause_decides_it_fails_with_a_situation(tmp_path, capsys):
    model = HEAD.replace("(outcome x (yes no) false)", "(outcome x (yes no) true)")
    status, _, err = run(tmp_path, capsys, model + "(clause {AA-01} (and a (not b)) (x yes))\n(clause {AA-02} (and b (not a)) (x no))\n")
    assert status == 1 and re.search(r"gap: no clause decides x in the situation: a=(true|false), b=\1 \(SPEC-19\)", err)


def test_spec_21_a_waived_gap_is_listed_and_does_not_fail(tmp_path, capsys):
    model = HEAD.replace("(outcome x (yes no) false)", "(outcome x (yes no) true)")
    model += "(clause {AA-01} (and a (not b)) (x yes))\n(clause {AA-02} (and b (not a)) (x no))\n"
    status, out, err = run(tmp_path, capsys, model + '(waive gap x (= a b) "neither or both: said elsewhere")\n')
    assert status == 0, err
    assert "waived: the gap in x where (= a b): neither or both: said elsewhere (SPEC-21)" in out
    # Only where it says: a gap outside it still fails.
    status, _, err = run(tmp_path, capsys, model + '(waive gap x (and a b) "both: said elsewhere")\n')
    assert status == 1 and "gap: no clause decides x in the situation: a=false, b=false" in err


def test_spec_20_a_clause_others_always_cover_fails_naming_it_and_the_clauses_needed(tmp_path, capsys):
    doc = DOC + "- **AA-05** Another.\n"
    model = HEAD + '(clause {AA-01} a (x yes))\n(clause {AA-02} (and a b) (x yes))\n(clause {AA-05} (not a) (x no))\n'
    status, _, err = run(tmp_path, capsys, model, doc)
    assert status == 1
    assert "redundancy: AA-02 demands nothing that AA-01 do not demand too wherever it applies (SPEC-20)" in err
    assert "redundancy: AA-01" not in err  # AA-01 holds where AA-02 does not


def test_spec_21_a_waived_redundancy_is_listed_and_does_not_fail(tmp_path, capsys):
    model = HEAD + '(clause {AA-01} a (x yes))\n(clause {AA-02} (and a b) (x yes))\n(waive redundancy {AA-02} "kept for its own test")\n'
    status, out, err = run(tmp_path, capsys, model)
    assert status == 0, err
    assert re.search(r"waived: the redundancy of AA-02: kept for its own test \(SPEC-21\)", out)


def test_spec_22_a_waiver_with_no_reason_fails_naming_it(tmp_path, capsys):
    model = HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} (and a b) (x yes))\n(waive redundancy {AA-02})\n"
    status, _, err = run(tmp_path, capsys, model)
    assert status == 1 and re.search(r"the waiver of the redundancy of AA-02@\w+ gives no reason", err)
    model = HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n(waive gap x a)\n"
    status, _, err = run(tmp_path, capsys, model)
    assert status == 1 and "the waiver of the gap in x where a gives no reason" in err


def test_a_directive_of_no_known_form_fails(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x maybe))\n(check-sat)\n")
    assert status == 1 and "(x maybe): no such outcome, or no such value of it" in err and "(check-sat)" in err


# --- the installer's model, on the repository's requirements ----------------------------------------------

def test_the_installers_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    out = capsys.readouterr().out
    assert "spec/models/installer/installer.smt2" in out and "spec/models/sessions/sessions.smt2: " in out and "passed" in out


def test_the_image_builds_model_passes_on_the_repositorys_requirements(capsys):
    """Found in its directory of its own (spec/models/image/), as every model is."""
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/image/image.smt2: " in capsys.readouterr().out


def test_the_configurations_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/configuration/configuration.smt2: " in capsys.readouterr().out


def test_the_agent_settings_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/agent-settings/agent-settings.smt2: " in capsys.readouterr().out


def test_the_polling_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/polling/polling.smt2: " in capsys.readouterr().out


def test_the_tokens_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/tokens/tokens.smt2: " in capsys.readouterr().out


def test_the_upstream_proxys_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/upstream-proxy/upstream-proxy.smt2: " in capsys.readouterr().out


def test_the_agents_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/agents/agents.smt2: " in capsys.readouterr().out


def test_the_chat_bridges_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/chat-bridge/chat-bridge.smt2: " in capsys.readouterr().out


def test_the_orchestrators_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/orchestrator/orchestrator.smt2: " in capsys.readouterr().out


def test_the_example_roles_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/example-roles/example-roles.smt2: " in capsys.readouterr().out


def test_the_gcp_vm_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/gcp-vm/gcp-vm.smt2: " in capsys.readouterr().out


def test_the_web_access_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/web-access/web-access.smt2: " in capsys.readouterr().out


def test_the_web_sessions_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/web-sessions/web-sessions.smt2: " in capsys.readouterr().out


def test_the_web_settings_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/web-settings/web-settings.smt2: " in capsys.readouterr().out


def test_spec_46_the_security_model_names_the_security_model_section():
    m, errors = check.read_model(SPEC / "models/security-model/security-model.smt2", "security-model.smt2")
    assert not errors
    assert [f"{f}: {h}" for f, h, _ in m.sections] == ["SECURITY.md: Security model"]


def test_the_dev_server_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/dev-server/dev-server.smt2: " in capsys.readouterr().out


def test_the_workspace_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/workspace/workspace.smt2: " in capsys.readouterr().out


def test_the_small_plugins_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/small-plugins/small-plugins.smt2: " in capsys.readouterr().out


def test_the_security_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/security-model/security-model.smt2: " in capsys.readouterr().out


def test_the_authentications_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/authentications/authentications.smt2: " in capsys.readouterr().out


def test_the_ci_model_passes_on_the_repositorys_requirements(capsys):
    assert check.main(["--z3", Z3]) == 0, capsys.readouterr().err
    assert "spec/models/ci/ci.smt2: " in capsys.readouterr().out


# --- SPEC-48, SPEC-49: coverage and the exempt list ------------------------------------------------------

COVER_DOC = "# R\n\n## Area\n\n### Part\n\n- **AA-01** x.\n\n### Other\n\n- **BB-01** y.\n"


def coverage(tmp_path, exempt, named):
    (tmp_path / "exempt.txt").write_text(exempt)
    reqs = {r.id: r for r in check.requirements("REQUIREMENTS.md", COVER_DOC)[0]}
    headings = {"REQUIREMENTS.md": check.requirements("REQUIREMENTS.md", COVER_DOC)[1], "SECURITY.md": set()}
    entries, errors = check.read_exempt(tmp_path / "exempt.txt", "exempt.txt")
    return errors + check.check_coverage(reqs, headings, named, entries, "exempt.txt")


def test_spec_48_only_headings_directly_holding_requirements_need_a_model(tmp_path):
    out = coverage(tmp_path, "", {("REQUIREMENTS.md", "Area › Part")})
    assert len(out) == 1 and "REQUIREMENTS.md: Area › Other" in out[0] and "SPEC-48" in out[0]


def test_spec_48_an_exempt_heading_needs_no_model(tmp_path):
    assert coverage(tmp_path, '; note\n(exempt "REQUIREMENTS.md: Area › Other" "why")\n',
                    {("REQUIREMENTS.md", "Area › Part")}) == []


def test_spec_48_no_exempt_list_is_an_empty_one(tmp_path):
    assert check.read_exempt(tmp_path / "none.txt", "none.txt") == ([], [])


@pytest.mark.parametrize("entry, named, says", [
    ('(exempt "REQUIREMENTS.md: Area › Gone" "why")', set(), "no such heading"),
    ('(exempt "REQUIREMENTS.md: Area › Other" "why")', {("REQUIREMENTS.md", "Area › Other")}, "a model names it"),
    ('(exempt "REQUIREMENTS.md: Area › Other" "  ")', set(), "no reason"),
    ('(exempt "REQUIREMENTS.md: Area › Other")', set(), "no reason"),
])
def test_spec_49_a_bad_exempt_entry_fails_naming_it(tmp_path, entry, named, says):
    out = coverage(tmp_path, entry + "\n", named | {("REQUIREMENTS.md", "Area › Part")})
    assert any(says in f and "exempt.txt:1" in f and entry.split('"')[1].split(": ")[1] in f for f in out), out


def test_an_exempt_entry_of_no_known_form_fails(tmp_path):
    out = coverage(tmp_path, "(exempted x)\n", {("REQUIREMENTS.md", "Area › Part"), ("REQUIREMENTS.md", "Area › Other")})
    assert len(out) == 1 and "exempt.txt:1" in out[0]


def copy_repo(tmp_path):
    (tmp_path / "spec/models/installer").mkdir(parents=True)
    for doc in check.DOCS:
        shutil.copy(SPEC / doc, tmp_path / "spec" / doc)
    shutil.copy(SPEC / "models/installer/installer.smt2", tmp_path / "spec/models/installer/installer.smt2")
    return tmp_path


def test_restoring_an_old_contradictory_wording_fails_with_the_ids_and_a_situation(tmp_path, capsys):
    """INST-56, removed: a run without --bind after one with it kept the service on the old HOST,
    which INST-109 now puts back on loopback."""
    root = copy_repo(tmp_path)
    old = ("When install.sh is run without `--bind` after a run with it, the web driver shall keep its service "
           "listening on the HOST the last `--bind` gave.")
    text = (root / "spec/REQUIREMENTS.md").read_text()
    anchor = text.index("- **INST-109**")
    (root / "spec/REQUIREMENTS.md").write_text(text[:anchor] + f"- **INST-56** {old}\n" + text[anchor:])
    with open(root / "spec/models/installer/installer.smt2", "a") as model:
        model.write(f"(clause INST-56@{check.digest(old)} (and web-applies (not bind) prev-bind) (listen host))\n")
    assert check.main(["--root", str(root), "--z3", Z3]) == 1
    err = capsys.readouterr().err
    found = re.search(r"contradiction: (INST-56 demands listen=host and INST-109 demands listen=loopback|"
                      r"INST-109 demands listen=loopback and INST-56 demands listen=host), both in "
                      r"the situation: (.*) \(SPEC-17\)", err)
    assert found, err
    situation = dict(kv.split("=") for kv in found.group(2).split(", "))
    assert situation["script"] == "install-sh" and situation["bind"] == "false" and situation["prev-bind"] == "true"


def test_changing_a_modelled_requirement_fails_until_its_clause_is_checked(tmp_path, capsys):
    root = copy_repo(tmp_path)
    text = (root / "spec/REQUIREMENTS.md").read_text()
    (root / "spec/REQUIREMENTS.md").write_text(text.replace("shall restart Docker only right after finding no container running",
                                                       "shall restart Docker only after finding no container running"))
    assert check.main(["--root", str(root), "--z3", Z3]) == 1
    assert re.search(r"INST-15: the reference's hash \w{12} is not its text's \w{12} \(SPEC-13\)", capsys.readouterr().err)


@pytest.mark.skipif(not os.access(Z3, os.X_OK), reason="no z3")
def test_the_pinned_solver_is_the_one_pyproject_names():
    import subprocess
    pinned = re.search(r'z3-solver==([\d.]+)', (REPO / "pyproject.toml").read_text()).group(1)
    said = subprocess.run([Z3, "--version"], capture_output=True, text=True).stdout
    assert said.startswith(f"Z3 version {'.'.join(pinned.split('.')[:3])}")


def test_only_spec_models_area_area_smt2_is_checked_and_stray_smt2_files_are_ignored(tmp_path, capsys):
    (tmp_path / "spec").mkdir()
    (tmp_path / "spec/REQUIREMENTS.md").write_text(DOC)
    (tmp_path / "spec/SECURITY.md").write_text("# Security\n")
    models = tmp_path / "spec/models"
    for rel in ["area/area.smt2", "foo.smt2", "area/extra.smt2", "area/deep/deep.smt2", "a/b/b.smt2"]:
        (models / rel).parent.mkdir(parents=True, exist_ok=True)
        (models / rel).write_text("(oops")
    assert check.main(["--root", str(tmp_path), "--z3", Z3]) == 1
    err = capsys.readouterr().err
    assert "spec/models/area/area.smt2" in err
    for stray in ["foo.smt2", "extra.smt2", "deep.smt2", "b.smt2"]:
        assert stray not in err


def test_spec_49_an_exempt_entry_naming_a_heading_another_entry_names_fails(tmp_path):
    out = coverage(tmp_path, '(exempt "REQUIREMENTS.md: Area › Other" "a")\n(exempt "REQUIREMENTS.md: Area › Other" "b")\n',
                   {("REQUIREMENTS.md", "Area › Part")})
    assert len(out) == 1 and "exempt.txt:2" in out[0] and "line 1" in out[0] and "SPEC-49" in out[0]
