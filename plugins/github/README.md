# GitHub

What is GitHub's of a project:

- in the container `gh` and `git`, logged in with the run's tokens: the one for the run's repository, and one for every other repository of the App, read-only but for issues. `gh pr create` aims at the role's target branch, and the agent
  is told what its tokens may do;
- on the dashboard the project's pull requests with their CI, its issues, each with a **Resolve** button, and its branches.

Switched on per project group, in the group's file: `{"plugins": {"github": {"enabled": true}}}`.

It has no credentials of its own: it takes tokens of the type `github-app` from whichever enabled plugin provides them, a role's for a run, the group's without a role for the dashboard. A run without such a token goes on
without a login; the dashboard then says why it lists nothing. The dashboard's token needs to read issues, checks and commit statuses, and to write pull requests to close one.

| Setting | Of | What it is |
|---|---|---|
| `resolveRole` | this machine | the role that **Resolve** starts; unset, it asks |

**Security.** The App's private key never enters the container, which sees only tokens that live an hour and are renewed every 40 minutes. The dashboard's token is never a run's.
