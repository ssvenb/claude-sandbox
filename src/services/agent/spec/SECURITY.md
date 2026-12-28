# Security requirements of `src/services/agent`

What `src/services/agent` shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Services › The agent service

- **AGS-10** If a path the agent's code gives for a run's home copy (AGS-04) is absolute, holds `..`, or leads through a link inside the copy, then the agent service shall refuse the request with the kind `bad_request`, writing nothing: what the agent left in the copy (a link out of it, say) is replaced, never written through.
