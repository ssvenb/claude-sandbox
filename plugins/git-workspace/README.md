# Git workspace

Clones the project's repository into `/workspace` and puts the agent on the run's branch: one of its own, `<prefix>/<yyyymmdd>-<RUN_ID>`, or the one that `run.sh --branch` names. The web UI's chat then lists
the files that the run changed, each with its diff.

Switched on per project; the repository is the project's own setting, `repo`:

```json
{"group": "work", "repo": "https://github.com/me/my-repo", "plugins": {"git-workspace": {"enabled": true, "baseBranch": "develop"}}}
```

Who works on the repository is the project group's to say, in the group's file:

| Setting | Of | What it is |
|---|---|---|
| `baseBranch` | project | the branch that a run's own is cut from; else the role's target branch, else the repository's default branch |
| `userName`, `userEmail` | group | the author of the agent's commits; else the group's branch prefix, else the agent's own name |
| `branchGuard` | group | on by default: a pre-push hook refuses every ref but the run's branch, and, where the role's token says which paths a push may change, a push that changes another |

Credentials for a private repository come from whichever plugin sets git up with a token; a public one needs none.

**Security.** The branch guard is a guardrail, no boundary: everything in the container is the agent's, and `git push --no-verify` skips it. What keeps the agent from a branch is the forge's own protection and what its token may do.
