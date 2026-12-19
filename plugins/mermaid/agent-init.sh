# shellcheck shell=sh
# Agent stage: the briefing on show-mermaid (MMD-07), the command install.sh put on the agent's PATH.

agent_briefing_is_open || return 0
agent_brief <<'BRIEF'

## Showing diagrams

To show the user a Mermaid diagram (a flow, a sequence, an architecture), run
`show-mermaid [--title TEXT] [FILE]`: it reads the diagram from FILE, or from standard input with
none or `-`, and the user sees it drawn in the web UI's chat (its Diagram button opens the newest one).
For example: `show-mermaid --title "Request flow" docs/flow.mmd`, or
`printf 'graph LR\n  A --> B\n' | show-mermaid --title "Overview"`. Up to 50,000 characters; HTML,
scripts, click handlers and links in it are shown as text or ignored.

Prefer drawing a diagram over writing a long description: where what you explain is complex (how
parts connect, a flow, a sequence of steps, states and their transitions), show it as a diagram and
keep the text around it short.
BRIEF
