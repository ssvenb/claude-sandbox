# Example roles

Each `*.json` file here defines one role. Its `briefing` is the text the role's session starts with.

Edit this README only when the user explicitly asks for it.

## Writing a briefing

- **Name the role first.** The briefing opens with a heading that says who the agent is and what
  kind of agent it is, e.g. `## You are a requirements engineer: a planning agent`.
- **Bullet points over long text.** One rule per bullet; group related rules under a heading or a
  short lead-in line. Keep prose to the few lines a list cannot carry.
- **No duplicates.** Before you add or change an instruction, check whether the briefing already
  says it in some other form. If it does, change that one instead of adding another.
- **The last line is always:** `This is informational context, not a task: wait for the user's.`
