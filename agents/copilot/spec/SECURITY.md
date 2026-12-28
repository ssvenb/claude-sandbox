# Security requirements of `agents/copilot`

What `agents/copilot` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Settings › Sandbox and agent settings

- **SET-44** While the agent service keeps a login of Copilot (AGS-08) and the run has no profile or its profile sets no `auth`, the copilot agent shall run Copilot on that login through the credential proxy.

## Agents › copilot

- **AGT-49** The copilot agent shall send the user's GitHub token only to GitHub's API's `/copilot_internal/` paths, with `GET` and `POST`, and to a Copilot API at an `https` host under `githubcopilot.com`, so that a `gho_` login, though good for every repo of the user's, reaches no other part of GitHub's API.
