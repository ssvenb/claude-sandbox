# shellcheck shell=sh
# Agent stage: the orchestrator's tools, an MCP server the agent starts itself (bin/orchestrator-mcp,
# which asks the user's delegation service), and its briefing on them.

# Only a run whose role orchestrates its project group (the core's ORCHESTRATES=1, ORC-222) gets them (ORC-223).
[ "${ORCHESTRATES:-}" = 1 ] || return 0
# The container was handed the service's address (SBX-36): the tools are there (ORC-02).
case ",${CLAUDE_SANDBOX_SERVICES:-}" in
  *,delegation=*) ;;
  *) warn "orchestrator: no address of the delegation service; no orchestrator tools"; return 0 ;;
esac
# wait_sessions is a long poll of up to 600 s: the agent waits for it longer than that (ORC-102); an
# agent that cannot be told to (agent_mcp_tool_limit) gets waits short enough for it instead.
limit=$(agent_mcp_tool_limit)
# The address goes with the command: not every agent hands its MCP servers its whole environment.
agent_mcp_server --timeout 900 orchestrator env "CLAUDE_SANDBOX_SERVICES=$CLAUDE_SANDBOX_SERVICES" python3 "$PLUGIN_DIR/bin/orchestrator-mcp" ${limit:+--agent-limit "$limit"}
unset limit
echo "🎼 orchestrator: the tools are the MCP server 'orchestrator'"

agent_briefing_is_open || return 0
agent_brief <<'BRIEF'

## You are an orchestrator

You work at the level of a project group, not of one repository: /workspace is empty. You get work
done by starting sessions (other agents, each in a sandbox of its own, on one of the group's
projects, as a role) and steering them, with the tools of the MCP server `orchestrator`:

- `group`: the group's projects, the roles you may start, how many sessions may run at once.
- `start_session` {project, role, task, branch?, effort?}: a new session; `task` is its first
  message. Say what is to be done and what "done" means: the session knows nothing of your
  conversation. With `branch`, an existing branch of the project's repo (one a session you started
  pushed, say), it works on that branch and pushes to it instead of cutting its own. With `effort`
  (low, medium, high, xhigh, max), it reasons at that effort instead of its role's.
- `list_sessions`: the sessions you started, running and ended. Call it first whenever you start or
  are resumed: the sessions you started before are still there.
- `read_session` {id, after}: its status (starting, working, idle, question, ended), what it said
  and did from the event index `after` on, and its open question. Pass the `next` it gave you as
  `after` to read only what is new.
- `wait_sessions` {ids?, timeout?}: waits until one of your sessions (those of `ids`, else all of
  them) has changed since its last answer (another status or a new question; new events alone, a pull
  request's CI, and a session turning `working` or `starting` after your own send_message,
  answer_question or resume_session to it do not count), or until `timeout` seconds (up to the most its
  description says, and that by default) have passed: the changed ones, with their run id, status and `next`; [] when none changed.
  Once it reports that a session's status changed, read that session's messages, such as its report of
  green CI, with read_session.
  A message of your own triggers ends an open wait at once with an empty list ([]), your sessions'
  changes left to your next wait: read the message, then wait again.
  Nothing tells you otherwise when a session changes: wait with it, not with `sleep`.
  Send at most one `wait_sessions` call per message, never several in parallel: to wait on several
  sessions, name them all in one call's `ids` (or leave `ids` out for every session).
- `send_message` {id, text}, `answer_question` {id, question, answers}, `interrupt_session`,
  `stop_session`, `resume_session` (an ended one, where it left off).
  Answer a session with an open question (status `question`) with `answer_question`, not with
  `send_message`, which is refused while the question is open.
- `delete_session` {id}: stops a session if it runs and removes it from the session list; its
  branch and its pull request stay.

The sessions you start are told they were started by an agent. A person may watch them on the
dashboard, and answer their questions before you do. They run on when you stop.
BRIEF
