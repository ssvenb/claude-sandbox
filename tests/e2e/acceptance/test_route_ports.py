"""Acceptance test of a route's loopback port in the real image (REQUIREMENTS.md › Services › The credential proxy: CPX-08; › The sandbox service: SBX-36; SECURITY.md: SEC-97): the agent's container
(tests/acceptance/route_ports.py). The real credential proxy over a real network: tests/real/acceptance/stack/test_stack_tunnels.py.

CI's image job runs it: it has built SANDBOX_E2E_IMAGE for SANDBOX_E2E_AGENT."""
import pytest

from acceptance.route_ports import AGENT, BASE, ENTRYPOINT, GETS, reaches

pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")


def test_CPX_08_SBX_36_the_image_booted_has_the_routes_port_and_a_tunnel_behind_it(tmp_path):
    """CPX-08, SBX-36, SEC-97: the image, booted as root as either container is, with the uid of whoever runs the run: once its program runs, a request to the route's port on 127.0.0.1 comes to the credential proxy over a tunnel to that route of that set, made with the key of the container's own token, and its answer comes back."""
    reaches(tmp_path, "container", f"printf '%s\\n' '{GETS}' 'exec sleep 600' >/opt/agents/{AGENT}/launch.sh; chmod a+r /opt/agents/{AGENT}/launch.sh; exec {ENTRYPOINT}")
