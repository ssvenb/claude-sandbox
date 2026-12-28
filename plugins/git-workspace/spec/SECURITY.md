# Security requirements of `plugins/git-workspace`

What `plugins/git-workspace` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Security model

- **SEC-04** Where git-workspace's branch guard (`branchGuard`) is on, the sandbox shall install a `pre-push` hook that rejects pushes of other branches; it shall be on by default (a guardrail).
