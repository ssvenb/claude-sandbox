# Requirements of `plugins/gcp-vm`

What the gcp-vm plugin shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

It gives a run one virtual machine with KVM at Google Compute Engine, on demand. One [sidecar](../../../src/services/sessions/spec/REQUIREMENTS.md#sidecars) creates the VM,
relays SSH to it and deletes it; the agent has the actions `gcp_up`, `gcp_status` and `gcp_down`.

## Settings

- **VM-51** The gcp-vm plugin shall have these settings:

| Setting | Scope | Is |
|---|---|---|
| `auth` | project group | required: the authentication that creates and deletes the VMs |
| `region` | project group | required: a region such as `europe-west4` |
| `project` | project group | the Google Cloud project; else the one that `auth` names, else the one in its service account's address |
| `network`, `subnetwork` | project group | the VM's network, `default`, and its subnetwork, none |
| `vmAuth` | project group | the authentication whose service account the VM has; none |
| `machineType` | project | a type with nested virtualization; `n2-standard-4` |
| `diskSizeGb` | project | the VM's disk; 50 |
| `image` | project | an image with systemd and Google's guest agent; Debian 12 |

- **VM-128** The gcp-vm plugin shall declare the type of authentications `gcp-service-account`, with the field `serviceAccount` and, optional, `project` and the file `credentialFile`.
- **VM-89** The plugin's README shall give the commands that set up a Google Cloud project for it: a role with only the permissions that the sidecar uses, the service account that has it, and the firewall rule that lets the host's address in at the VMs' port 22.

## The VM

- **VM-61** When the agent asks for `gcp_up` and the run has no VM, the sidecar shall create one, `sandbox-vm-<RUN_ID>`, with nested virtualization on, and `gcp_up` shall answer with its description once it takes an SSH login, or fail after 10 minutes, leaving no VM.
- **VM-67** The sidecar shall create the VM in the first of the region's zones, by name, that has room for the machine type; if none has or a quota is full, then `gcp_up` shall fail, leaving no VM, with a message that says which.
- **VM-63** When the agent asks for `gcp_status`, the gcp-vm plugin shall answer with the VM's state, zone and machine type, when Google deletes it and since when no SSH connection to it is open, or, where there is none, why the last one ended.
- **VM-55** The agent shall reach the VM with `ssh gcp`, `scp` and `rsync` as the user `agent`, who has `sudo`, without a key in its container: the sidecar takes the connection and logs in to the VM with a key of its own.
- **VM-87** The VM shall have the service account of `vmAuth`, whose roles are then what the agent may do at Google, and none where `vmAuth` is not set.
- **VM-72** While a run has a VM, the project's view shall show it at that run, with a link to it in the Google Cloud console and the action `gcp_down` for the user.

## The VM's end

- **VM-64** When `gcp_down` is asked for or the session ends, the sidecar shall have Google accept the VM's deletion before it ends itself, and not wait until the VM is gone.
- **VM-79** When no SSH connection to the VM has been open for 15 minutes, the sidecar shall delete the VM and end, whatever runs in it.
- **VM-82** Google shall delete each VM with its disk 5 hours after it started, whatever happens to the host, and the sidecar shall end within 60 s after that.
- **VM-129** The gcp-vm plugin's briefing and the answer of `gcp_up` shall tell the agent that the VM and its disk are deleted 15 minutes after the last SSH connection to it was closed, that a process left running in it does not count, so that a long job needs a connection that stays open, and that it is deleted in any case 5 hours after its start.
- **VM-83** When the sidecar starts, it shall delete a VM of the run that an earlier sidecar left behind.
