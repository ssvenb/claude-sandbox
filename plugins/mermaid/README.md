# Mermaid diagrams

Lets the agent show you a [Mermaid](https://mermaid.js.org/) diagram. Its command prints the diagram into the conversation; the chat's **Diagram** button then opens the newest one, drawn, in a tab of its own that follows the agent's newer ones.

```bash
show-mermaid --title "Request flow" docs/flow.mmd
echo 'graph LR; A-->B' | show-mermaid
```

Switched on per role and project group, in `roles.json`: `groupSettings.<group>.plugins.mermaid.enabled`. A diagram has at most 50,000 characters.

**Security.** A diagram is the agent's text: its tab runs none of its scripts, click handlers or links and loads nothing from elsewhere.
