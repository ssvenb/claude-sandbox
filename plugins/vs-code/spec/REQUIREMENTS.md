# Requirements of `plugins/vs-code`

What the vs-code plugin shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## VS Code

- **VSC-01** Where the vs-code plugin is enabled, a run shall have a [sidecar](../../../src/services/sessions/spec/REQUIREMENTS.md#sidecars) for the user, started when the user first asks for it, which serves VS Code in the browser on the run's `/workspace` and has no outbound network.
- **WEB-110** The sidecar shall run VS Code's server in a release that the plugin pins by its SHA-256, and accept its licence terms on the user's behalf, which the README shall say.
- **WEB-142** What the user sets and installs in VS Code shall be kept for that run alone, until the run is deleted for good.
