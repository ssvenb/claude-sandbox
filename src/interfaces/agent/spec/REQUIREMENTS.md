# Requirements of `src/interfaces/agent`

What the agent interface shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Agents

- **AGT-01** A run shall have exactly one agent, the one that its project group names.
- **AGT-04** A run's image shall hold the program of its own agent and of no other.
- **AGT-103** An agent's manifest, `agent.json`, shall declare its name, how its program is installed in the image and in which version, its settings, the types of authentications that it takes, whether it takes a model and a reasoning effort, where its managed settings lie, and, where it has a sign-in, the command of it and where that leaves the login.
- **AGT-74** An agent's `agent.py` shall declare what a run gets of it as a plugin's `plugin.py` does, and the code that renews its login, lists its models and gives the routes that it reaches its API by.
- **SET-02** The sandbox shall install the version of the agent's program that the agent's profile names, else the newest that its registry has, and turn the program's own updates off.
- **AGT-104** When the agent's container is ready, the sandbox shall start the agent's `launch.sh` with the briefing, the first prompt, the model and the effort in its environment, for a terminal the program itself and for a chat the agent's chat bridge.
- **AGT-105** An agent's chat bridge shall take prompts, answers, interrupts, another model or effort and questions of a side chat, and give what the agent says and does, its plan, its questions and its slash commands as the events of one format, the same for every agent, so that the sessions service and the pages know no agent.
- **AGT-106** An agent's chat bridge shall confirm each prompt once the agent has it, and take none twice.
- **AGT-107** The agent's program shall know the actions service as an MCP server from its start, and wait for a tool of it as long as the action may take (ACT-07).
