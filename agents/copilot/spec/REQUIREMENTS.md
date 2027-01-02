# Requirements of `agents/copilot`

What the copilot agent shall do. What holds of every agent is in [the agent interface's requirements](../../../src/interfaces/agent/spec/REQUIREMENTS.md).

## The agent

- **AGT-101** The copilot agent shall run GitHub Copilot CLI (`@github/copilot`, npm) with every tool, path and address approved (`--allow-all`).
- **AGT-87** The copilot agent shall give a run's conversation the name `sandbox-<run ID>` and go on with it when the run is resumed, in a terminal and a chat alike.

## Login

- **AGT-33** The copilot agent shall reach GitHub's API and the Copilot API by a secret route each, with the `copilot-token` that the profile names, else with the login of the dashboard's sign-in; if there is neither, then the run shall be refused, saying how to get one.
- **AGT-98** The copilot agent shall declare the authentication type `copilot-token` with the field `token`, a secret: a fine-grained token with "Copilot Requests", or one of Copilot's or `gh`'s own.
- **AGT-49** The copilot agent's routes shall send the user's token to GitHub's API under `/copilot_internal/` alone, with `GET` and `POST`, and to an `https` host under `githubcopilot.com`, the one that GitHub names for the account.
- **AGT-93** The copilot agent's sign-in shall show an address and a code for the user to type in there; its login is not renewed, and one that has ended another sign-in replaces.
