"""The shipped agents' host sides, as the agent interface takes them."""
from interfaces.agent.host import agents
from support.harness import REPO


def test_every_agent_shipped_has_its_host_side_in_its_agent_py_alone():
    """AGT-82: none of the checkout's agents has a bash host side, and each one's agent.py loads."""
    for directory in sorted((REPO / "agents").glob("*/agent.json")):
        agent = agents.resolve_agent({"AGENT": directory.parent.name})
        assert not [n for n in agents.BASH_HOST_SIDE if (agent.dir / n).exists()], agent.name
        assert (agent.dir / "agent.py").is_file() and agents.load(agent).name == agent.name
