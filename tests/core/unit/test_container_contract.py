"""src/contract/container: the stage runner and agent framework in the image, sourced by `sh`."""
from support.harness import REPO

# --- src/contract/container/plugins.sh, src/contract/container/agents.sh -------------------------------------------------

def test_stages_run_in_the_order_the_host_resolved(sb):
    root = sb.tmp / "plugins"
    for name in ("a", "b", "c"):
        (root / name).mkdir(parents=True)
    for name in ("a", "b"):
        (root / name / "agent-init.sh").write_text(
            f'echo "$PLUGIN_NAME:$PLUGIN_DIR" >>"$AGENT_PROMPT_FILE"\nexport FROM_{name}=1\n')
    run = sb.sh('plugin_run_stage agent-init\necho "a=$FROM_a b=$FROM_b after=${PLUGIN_NAME-unset}"',
                PLUGIN_ROOT=root, ENABLED_PLUGINS="b ghost c a").ok()
    assert run.prompt == f"b:{root}/b\na:{root}/a\n"
    assert run.out == "a=1 b=1 after=unset\n"   # sourced: exports reach the rest of the boot
    assert "Unknown plugin 'ghost'" in run.err


def test_settings_fragments_of_enabled_plugins(sb):
    run = sb.sh("plugin_settings_files", ENABLED_PLUGINS="github-auth agent-status netbird gcp-auth").ok()
    assert run.out == f"{REPO}/plugins/agent-status/settings.json\n"
    assert sb.sh("plugin_settings_files", ENABLED_PLUGINS="").ok().out == ""


def test_container_agent_framework(sb):
    run = sb.sh('echo "$AGENT $AGENT_DIR"; agent_meta .managedSettings; agent_run_stage no-such-stage; echo ok',
                AGENT=None).ok()
    assert run.out == f"claude {REPO}/agents/claude\n/etc/claude-code/managed-settings.json\nok\n"
    sb.sh("true", AGENT="nope").dies("Unknown agent 'nope'")
