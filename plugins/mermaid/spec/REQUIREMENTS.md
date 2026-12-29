# Requirements of `plugins/mermaid`

What `plugins/mermaid` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### mermaid

The agent shows the user a [Mermaid](https://mermaid.js.org/) diagram: `show-mermaid` prints it in a
marked block, which the session's conversation carries like any tool call's output; the plugin's page
part finds the newest one among the session's tool calls and draws it in a tab of its own. Nothing of the diagram passes through the host but the conversation.

```bash
show-mermaid --title "Request flow" docs/flow.mmd
echo 'graph LR; A-->B' | show-mermaid
```

- **MMD-01** The mermaid plugin shall be switched on per role and project group (`groupSettings.<group>.plugins.mermaid.enabled` in `roles.json`, PLG-02), off by default like every other plugin (PLG-01, PLG-05), and run, for every agent, only where the run's role switches it on for the run's project group.
- **MMD-02** Where the mermaid plugin is enabled, the agent shall have in its container the command `show-mermaid [--title TEXT] [FILE]`, which reads a Mermaid diagram from `FILE`, or from its standard input where no `FILE` or `-` is given.
- **MMD-03** When `show-mermaid` has read a diagram that none of MMD-04, MMD-05, MMD-06 refuses, it shall print on its standard output the diagram and its title (`--title`'s, else none) in one block marked as a diagram of the mermaid plugin, say that the diagram is shown in the session's chat, and exit with status 0.
- **MMD-04** If `FILE` does not exist or cannot be read, or the diagram holds nothing but blanks, then `show-mermaid` shall stop with an error message naming the file or saying that the diagram is empty, print no diagram, and exit with status 1.
- **MMD-05** If the diagram is longer than 50,000 characters, then `show-mermaid` shall stop with an error message naming the limit of 50,000 characters, print no diagram, and exit with status 1.
- **MMD-06** If `show-mermaid` is given an argument other than `--title TEXT`, one `FILE` and `-`, then it shall stop with an error message giving its usage, print no diagram, and exit with status 2.
- **MMD-07** Where the mermaid plugin is enabled, it shall brief the agent that `show-mermaid` shows a Mermaid diagram to the user in the web UI's chat, and how to call it.
- **MMD-08** The mermaid plugin's page part shall take as the session's newest diagram the last block of MMD-03 in what came back from the session's tool calls, in the conversation's order, whatever tool or agent ran `show-mermaid`.
- **MMD-09** While the session's tool calls hold a diagram (MMD-08), the web UI shall show in the chat's header one **Diagram** button, its tooltip the newest diagram's title where it has one; while they hold none, no such button.
- **MMD-10** When the user clicks the **Diagram** button, the web UI shall open the mermaid plugin's diagram page for the session, one tab per session, showing the newest diagram drawn, the tab titled with the diagram's title (else **Diagram**) and the session's title.
- **MMD-11** While the diagram's tab is open, when the agent shows a newer diagram, the tab shall show the newer one within 3 s, without a click.
- **MMD-12** The diagram's tab shall draw the diagram in the light or dark theme that the pages show.
- **MMD-17** The diagram's tab shall show the drawn diagram below the tab's header, which shall cover no part of it when the tab is scrolled to its top, and shall show every part of the diagram, from its topmost element (a subgraph's title, say) to its lowest, or, where the diagram is taller than the room below the header, let the user scroll to every part of it.
- **MMD-13** If Mermaid cannot parse or draw the diagram, then the diagram's tab shall show Mermaid's error message and the diagram's source as text in place of the drawing.
- **MMD-15** The mermaid plugin's web part shall bring the Mermaid library it draws with as a dependency of its own, pinned by its own lock file, so that neither the pages' own `package.json` nor its lock file names it.
- **MMD-16** While a session's run started with the mermaid plugin because its role alone switches it on for the run's project group (MMD-01), when the session's tool calls hold a diagram (MMD-08), the web UI shall show the **Diagram** button (MMD-09) in that session's chat header.
- **MMD-14** If the diagram's tab is opened for a session whose tool calls hold no diagram (MMD-08), then the tab shall say that the session has shown no diagram yet, and show the newest diagram within 3 s of one being shown (MMD-11).
