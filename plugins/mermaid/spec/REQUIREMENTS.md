# Requirements of `plugins/mermaid`

What the mermaid plugin shall do. What holds of every plugin is in [the plugin interface's requirements](../../../src/interfaces/plugin/spec/REQUIREMENTS.md).

## Diagrams in the chat

- **MMD-02** The agent shall have the command `show-mermaid [--title TEXT] [FILE]`, which reads a Mermaid diagram of at most 50,000 characters from the file or its standard input and prints it in a marked block; if the diagram is empty, too long or not to be read, then it shall say so and exit with status 1.
- **MMD-07** The mermaid plugin shall brief the agent that `show-mermaid` shows the user a diagram.
- **MMD-09** While a chat holds such a block, its header shall show a **Diagram** button, which opens the newest diagram, drawn, in a tab of its own.
- **MMD-11** While that tab is open and the agent shows a newer diagram, the tab shall show the newer one within 3 s.
- **MMD-13** If Mermaid cannot draw the diagram, then the tab shall show its error and the diagram's source.
