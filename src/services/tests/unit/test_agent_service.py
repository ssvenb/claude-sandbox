"""src/services/agent: how plugins and the agent reach each other without knowing each other. The
container's half (the briefing, the managed policy, the launch command, who the agent is) is
sourced by `sh`, the host's (the agent's home, credentials a plugin brings) by `bash`."""
import json
import subprocess

import pytest
from support.harness import REPO

SERVICE = REPO / "src/services/agent/container/agent-service.sh"


def sh(snippet, tmp_path, **env):
    """snippet in a container shell with the service sourced, and nothing else: no briefing open."""
    return subprocess.run(["sh", "-c", f'set -e\n. "{SERVICE}"\n{snippet}'], capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path), "SANDBOX_LIB": str(REPO / "src"), **env})


# --- the briefing --------------------------------------------------------------------------------

def test_the_briefing_opens_with_what_it_is_given_and_closes_into_the_agents_prompt(tmp_path):
    """The role's briefing first (never run: it is text), then what was added, as $AGENT_PROMPT."""
    done = sh('agent_briefing_open "$ROLE"\nagent_brief "from a plugin" "a second line"\nprintf "piped, " | agent_brief\n'
              'agent_brief <<TEXT\nand a heredoc\nTEXT\nfile=$AGENT_PROMPT_FILE\nagent_briefing_close\n'
              'printf "%s" "$AGENT_PROMPT"; [ ! -e "$file" ] && [ -z "${AGENT_PROMPT_FILE:-}" ] && echo " [closed]"',
              tmp_path, ROLE="## Rules\n\nBe careful. $(not run)")
    assert done.returncode == 0, done.stderr
    assert done.stdout == "## Rules\n\nBe careful. $(not run)\nfrom a plugin\na second line\npiped, and a heredoc [closed]\n"


def test_without_a_role_the_briefing_starts_empty(tmp_path):
    assert sh('agent_briefing_open\ncat "$AGENT_PROMPT_FILE"; agent_briefing_close; echo "[$AGENT_PROMPT]"', tmp_path).stdout == "[]\n"


def test_what_is_said_where_no_briefing_is_open_goes_nowhere(tmp_path):
    """A container with no agent in it (dev-server's demo) runs plugins' stages all the same."""
    done = sh('agent_briefing_is_open && echo open\nagent_brief "lost"\necho "also lost" | agent_brief\n'
              'agent_briefing_open\nagent_briefing_is_open && echo open', tmp_path)
    assert (done.returncode, done.stdout, done.stderr) == (0, "open\n", "")
    assert list(tmp_path.iterdir()) != []  # only the briefing that was opened


# --- the launch command, who the agent is --------------------------------------------------------

def test_a_wrapper_replaces_the_agents_launch_command_for_what_it_starts(tmp_path):
    assert sh('agent_launch_wrap "strace -f agent"\nsh -c \'echo "$AGENT_LAUNCH_CMD"\'', tmp_path).stdout == "strace -f agent\n"


def test_who_the_agent_is_reaches_the_plugins_and_what_they_start(tmp_path):
    done = sh('agent_identity_set name copilot\nagent_identity_set gitName "GitHub Copilot CLI"\nagent_identity_set gitEmail ""\n'
              'echo "$(agent_identity name)|$(agent_identity gitName)|$(agent_identity gitEmail)|$(agent_identity branchPrefix)"\n'
              f'sh -c \'. "{SERVICE}"; agent_identity gitName\'', tmp_path)
    assert done.stdout == "copilot|GitHub Copilot CLI||\nGitHub Copilot CLI"


@pytest.mark.parametrize("call", ['agent_identity_set "x; touch pwned" v', 'agent_identity "x; touch pwned"', "agent_identity_set '' v"])
def test_a_field_that_is_no_name_is_refused_not_evaluated(tmp_path, call):
    done = sh(f"cd {tmp_path}\n{call}", tmp_path)
    assert done.returncode != 0 and "is not a field's name" in done.stderr and not (tmp_path / "pwned").exists()


# --- the managed policy --------------------------------------------------------------------------

def test_the_fragments_are_merged_over_the_base_policy_where_the_agent_reads_it(tmp_path):
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    one.write_text(json.dumps({"hooks": {"Stop": [{"from": "one"}]}, "env": {"A": "1"}}))
    two.write_text(json.dumps({"hooks": {"Stop": [{"from": "two"}]}, "env": {"A": "2"}}))
    target = tmp_path / "etc/agent/managed-settings.json"
    done = sh(f'agent_settings_add "{one}"\nagent_settings_add "{two}"\nagent_settings_write "{target}"\nstat -c %a "{target}"', tmp_path)
    assert done.returncode == 0 and done.stdout == "444\n", done.stderr
    merged = json.loads(target.read_text())
    base = json.loads((REPO / "src/services/agent/container/settings-base.json").read_text())
    assert merged["hooks"]["Stop"] == [{"from": "one"}, {"from": "two"}] and merged["env"]["A"] == "2"
    assert all(merged[k] == v for k, v in base.items() if k not in ("hooks", "env"))


def test_without_fragments_the_policy_is_the_base(tmp_path):
    target = tmp_path / "managed.json"
    assert sh(f'agent_settings_add\nagent_settings_write "{target}"', tmp_path).returncode == 0
    assert json.loads(target.read_text()) == json.loads((REPO / "src/services/agent/container/settings-base.json").read_text())


def test_sourcing_it_twice_keeps_what_was_said(tmp_path):
    """Both interfaces source it: the second time must not empty the fragments handed so far."""
    done = sh(f'agent_settings_add /a.json\n. "{SERVICE}"\necho "[$AGENT_SETTINGS_FRAGMENTS]"', tmp_path)
    assert done.stdout == "[ /a.json]\n"


# --- the host's half -----------------------------------------------------------------------------

def test_the_agents_home_is_kept_for_a_plugin_to_take(sb):
    run = sb.bash('echo "[${AGENT_HOME_SPEC[*]}]"\nagent_home_handed "mount:rw:/home/node:/h" "env:X=a b"\n'
                  'printf "%s\\n" "${AGENT_HOME_SPEC[@]}"\nagent_home_handed\necho "[${AGENT_HOME_SPEC[*]}]"').ok()
    assert run.out == "[]\nmount:rw:/home/node:/h\nenv:X=a b\n[]\n" and run.spec == []


def test_a_plugin_may_bring_the_agents_credentials(sb):
    """What an agent's host.sh asks before it demands credentials of its own."""
    ask = 'agent_auth_provided && echo provided || echo "not provided"'
    assert sb.bash(f"{ask}\nagent_auth_provide\n{ask}").ok().out == "not provided\nprovided\n"
    assert sb.bash(ask, AGENT_AUTH_PROVIDED="1").ok().out == "provided\n"  # or the stage's environment says so


# --- the tools it is given -----------------------------------------------------------------------

def test_mcp_servers_are_collected_for_the_agents_launch(tmp_path):
    """Each a name, a command and its arguments (dashes and spaces kept as they are); a second of a
    name replaces the first."""
    done = sh('agent_mcp_server dev-server python3 -I "/opt/plugins/dev-server/bin/mcp-server"\n'
              'agent_mcp_server gcp_vm first\nagent_mcp_server gcp_vm vm --flag "two words" -n\n'
              'sh -c \'echo "$AGENT_MCP_SERVERS"\'', tmp_path)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "dev-server": {"command": "python3", "args": ["-I", "/opt/plugins/dev-server/bin/mcp-server"]},
        "gcp_vm": {"command": "vm", "args": ["--flag", "two words", "-n"]}}


def test_an_mcp_server_may_have_the_agent_wait_longer_for_its_tool_calls(tmp_path):
    """ORC-102: --timeout SECONDS, as the agents' configs take it (milliseconds); without, the agent's own."""
    done = sh('agent_mcp_server --timeout 900 orchestrator python3 /opt/o\nagent_mcp_server plain cmd\n'
              'sh -c \'echo "$AGENT_MCP_SERVERS"\'', tmp_path)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"orchestrator": {"command": "python3", "args": ["/opt/o"], "timeout": 900000},
                                       "plain": {"command": "cmd", "args": []}}


def test_an_agent_says_how_long_it_gives_a_tool_call_for_a_plugin_to_read(tmp_path):
    """ORC-102: agent_mcp_tool_limit SECONDS (the agent's stage) and agent_mcp_tool_limit (a plugin's)."""
    done = sh('printf "[%s]" "$(agent_mcp_tool_limit)"\nagent_mcp_tool_limit 60\nprintf "[%s]" "$(agent_mcp_tool_limit)"', tmp_path)
    assert done.returncode == 0 and done.stdout == "[][60]", done.stderr
    done = sh("agent_mcp_tool_limit soon", tmp_path)
    assert done.returncode != 0 and "takes seconds" in done.stderr


@pytest.mark.parametrize("call, message", [
    ("agent_mcp_server --timeout soon name cmd", "--timeout takes seconds"),
    ("agent_mcp_server --timeout", "--timeout takes seconds"),
    ('agent_mcp_server "x; touch pwned" cmd', "is not a server's name"),
    ("agent_mcp_server '' cmd", "is not a server's name"),
    ("agent_mcp_server name", "name has no command"),
])
def test_an_mcp_server_without_a_name_or_a_command_is_refused(tmp_path, call, message):
    done = sh(f"cd {tmp_path}\n{call}\necho \"[${{AGENT_MCP_SERVERS:-}}]\"", tmp_path)
    assert done.returncode != 0 and message in done.stderr and not (tmp_path / "pwned").exists()
