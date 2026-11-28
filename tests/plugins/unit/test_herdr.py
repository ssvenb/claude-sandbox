"""plugins/herdr: the label on the docker process inside a herdr pane."""
import pytest

# --- herdr, dev-server ------------------------------------------------------

@pytest.mark.parametrize("herdr_env, expected", [("1", "HERDR_AGENT=copilot"), (None, "")])
def test_herdr_labels_the_docker_process_inside_a_herdr_pane(sb, herdr_env, expected):
    run = sb.bash("ENABLED_PLUGINS=herdr\nplugins_host_stage\nenv | grep '^HERDR_AGENT=' || true",
                  HERDR_ENV=herdr_env, AGENT="copilot").ok()
    assert run.out.strip() == expected
    assert run.args == []
