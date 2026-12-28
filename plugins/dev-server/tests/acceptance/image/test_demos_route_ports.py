"""Acceptance test of a route's loopback port in the demo's container, in the real image (CPX-08, SBX-36, SEC-97; tests/acceptance/route_ports.py): dev-server's demo-server brings it up as the agent's container does
(tests/e2e/acceptance/test_route_ports.py). CI's image job runs it."""
import pytest

from acceptance.route_ports import BASE, reaches

pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")


def test_CPX_08_SBX_36_the_demos_container_has_the_routes_port_and_a_tunnel_behind_it(tmp_path):
    """CPX-08, SBX-36, SEC-97: the image, booted as root as either container is, with the uid of whoever runs the run: once its program runs, a request to the route's port on 127.0.0.1 comes to the credential proxy over a tunnel to that route of that set, made with the key of the container's own token, and its answer comes back."""
    reaches(tmp_path, "sibling", "mkdir -p /workspace/.git; exec /opt/plugins/dev-server/bin/demo-server")
