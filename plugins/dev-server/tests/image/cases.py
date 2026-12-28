"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
from support.image import boot


def test_dev_server_starts_the_projects_server_at_boot(image):
    """And the agent controls it with its MCP tools, as the agent starts them (from
    $AGENT_MCP_SERVERS: python3 -I, the agent service's mcp_tools from $SANDBOX_LIB), not by a
    paragraph of its briefing."""
    call = '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"status","arguments":{}}}'
    probe = ("sleep 2; /opt/plugins/dev-server/bin/sandbox-server status >/dev/null && echo running\n"
             "curl -fsS -o /dev/null http://127.0.0.1:8124/ && echo serving\n"
             "cmd=$(printf '%s' \"$AGENT_MCP_SERVERS\" | jq -r '.\"dev-server\" | [.command] + .args | @sh')\n"
             f"printf '%s\\n' '{call}' | eval \"$cmd\" | jq -r '.result.content[0].text'")
    b = boot(image, "dev-server", probe, DEV_SERVER_COMMAND="python3 -m http.server 8124")
    out = b.out.splitlines()
    assert out[:2] == ["running", "serving"]
    assert out[2].startswith("Running (pid ") and out[2].endswith("): python3 -m http.server 8124"), b.log
    assert "8124" not in b.briefing and "sandbox-server" not in b.briefing
