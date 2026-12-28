# Requirements of `plugins/data-mounts`

What `plugins/data-mounts` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### data-mounts

- **DM-01** Where the data-mounts plugin is enabled, it shall have the sandbox service mount the project's persistent data directory at `/data` by calling `run.pass_data_dir("/data", read_only)` (SBX-09), passing no host path and making no directory itself (SVC-50), so files survive from one session to the next.
- **DM-02** Where `readOnly` is `true` (default `false`), the data-mounts plugin shall let the agent read `/data` but not change it.
- **DM-03** While `readOnly` is off, anything the agent writes to `/data` shall be kept, as the user's, in the project's data directory of the stack's volume (STK-21), where the project's later runs find it.
- **DM-05** The data-mounts plugin's description and the README shall say that a project's data lies in the stack's volume, so that from the host nobody but root can put a file there or take one out.
