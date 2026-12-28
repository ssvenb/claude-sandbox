"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
import json

from support.image import boot


def test_upstream_proxy_reaches_the_upstream_with_the_hosts_credential(image):
    """The core's forwarder (agent-setup.sh) has the route at its loopback port, as the file of the routes
    says, and tunnels to the credential proxy with the container's token (CPX-08)."""
    b = boot(image, "e2e-upstream upstream-proxy",
             "curl -sf -H 'Authorization: Bearer placeholder' http://127.0.0.1:8099/hello", CLAUDE_SANDBOX_SERVICES="credproxy=127.0.0.1:17814")
    seen = json.loads(b.out)
    assert seen["path"] == "/hello" and seen["headers"]["Authorization"] == "Bearer upstream-secret"
    assert "upstream-secret" not in json.dumps(b.env)
    assert "- `api` at http://127.0.0.1:8099" in b.briefing
