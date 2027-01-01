# Google Cloud VM

One Compute Engine VM per sandbox, with nested KVM, which the agent starts with a tool of its own (or `gcp up`) and reaches with `ssh gcp`.

Its account, project, region and network are the project group's (the group's file), its size, image and briefing the project's, where it is switched on:

```json
{"plugins": {"gcp-vm": {"auth": "vms", "region": "europe-west3"}}}
```

```json
{"plugins": {"gcp-vm": {"enabled": true, "machineType": "n2-standard-4", "diskSizeGb": 50}}}
```

| Setting | What it is |
|---|---|
| `auth` | required: the `gcp-service-account` authentication that creates and deletes the VMs, on the sandbox's own identity at Google (the menu General says how to register it) or with an uploaded credential file. Its account needs `roles/compute.instanceAdmin.v1` on the project, or the permissions that this plugin's requirements list |
| `region` | required: where the VMs run; the zones that are up are tried in turn |
| `project` | whose quota they count against; the service account's by default |
| `network`, `subnetwork` | the VPC network (`default`). A firewall rule has to let this host's address in on TCP 22 to the network tag `claude-sandbox-vm` |
| `vmAuth` | a service account that is attached to the VM, so that the agent can use Google Cloud from inside it; none by default |
| `machineType`, `diskSizeGb`, `image` | the VM; a type with nested virtualization, not E2 or Arm |
| `briefing` | what the agent is told about the VM besides |

The VM is deleted on `gcp down`, after 5 minutes with nothing connected and none of the agent's processes left in it, when the run ends, and by Google itself 5 hours after its start.
What its broker did is in the run's log, `broker.log`.

**Security.** The credentials that create VMs stay with a broker beside the sandbox and never enter the agent's container. What `vmAuth` names, the agent has: give it only what the VM needs.
