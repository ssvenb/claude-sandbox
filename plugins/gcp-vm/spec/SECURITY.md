# Security requirements of `plugins/gcp-vm`

What the gcp-vm plugin shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## The sidecar and the VM

- **VM-101** The sidecar shall give the agent nothing but SSH to the VM: not the token of `auth`, not its SSH key, no command in the sidecar and no connection from it to anything else.
- **SEC-69** If `vmAuth` names the same service account as `auth`, then the run shall be refused, since the agent would have in the VM the identity that creates VMs.
- **SEC-71** The sidecar shall log in only to a VM that shows the SSH host key which Google's API gives for it, and the VM shall take no key but the sidecar's, also where the Google Cloud project has keys for all its VMs.
