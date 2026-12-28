"""The agent in the real image, booted (tests/support/image.py): how it is started there; tests/e2e runs these with the image's own."""
import subprocess

# It has no terminal interface: its launch.sh refuses one, so a boot into the stand-in agent, which every terminal test is, is not its to run.
TERMINAL, EFFORT = False, ""
TOOLS = []


def test_a_chat_only_agents_cli_runs_on_the_sandboxs_node(image):
    done = subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", image, "-c", "dsh --version"],
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout + done.stderr
