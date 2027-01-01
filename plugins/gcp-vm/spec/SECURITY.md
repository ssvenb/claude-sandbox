# Security requirements of `plugins/gcp-vm`

What `plugins/gcp-vm` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Services › The sandbox service

- **SEC-82** The gcp-vm plugin shall have its broker listen in the broker's own container alone (SBX-39), on no port and no socket of the host.

## Plugins › gcp-vm

- **VM-59** The broker shall act as the `gcp-service-account` authentication named by `auth`, its token minted with the credential that the authentication's `credentialFile` variable names (AUTH-04), of whichever type of AUTH-43 or USR-12 it is, by having it act as the entry's `serviceAccount`, or directly where it is that account's own.
- **VM-101** The gcp-vm plugin shall hand the agent's container nothing of the broker but its address on the agent's network and the secret of SBX-39.
- **VM-107** The gcp-vm plugin shall give the agent no Google identity of its own that can create VMs; what the roles of the `vmAuth` account allow is the user's responsibility.
- **SEC-69** If `gcp up` is to create a VM and `vmAuth`'s `serviceAccount` is the `auth` authentication's own, then the broker shall create none and have `gcp up` exit 1 with an error message saying that the VM may not carry the broker's identity, before it lists the zones.
- **VM-108** The broker shall run its quota check on every `gcp up` that would create a VM, before it creates one, with no way for the agent to skip it.
- **VM-73** The broker shall make its own SSH key once per run, which never leaves the host, and the agent's anew for each VM it creates, which it hands the sandbox only through the credentials service (`put_credential`, CRED-02) as a file of its own in `/run/credentials`, mounted read-only (SEC-10), put at the VM's creation and removed (`remove_credential`, CRED-03) at its deletion, since Google deletes the VM within 5 hours (VM-82).
- **VM-74** The broker shall put both keys into the VM's `startup-script` metadata, which creates at every boot the users `agent` (with sudo) and `broker`, each with its key as its `~/.ssh/authorized_keys`, so that access works with OS Login on or off (not the `ssh-keys` metadata, nor `enable-oslogin=FALSE`, which `constraints/compute.requireOsLogin` refuses).
- **VM-75** The broker shall block project-wide SSH keys on the VM.
- **SEC-70** When `gcp up` creates the VM, the broker shall learn the VM's SSH host keys, before any SSH login to it, from the guest attributes (`hostkeys/`) that the VM's guest agent publishes.
- **SEC-71** The broker's SSH logins to the VM and the agent's `ssh gcp` shall accept only the host keys the broker learnt for the VM, and refuse a VM that presents another.
- **SEC-72** If the broker cannot learn the VM's host keys within the 5 minutes of VM-119, or the VM presents another host key at `gcp up`'s first login, then the broker shall delete the VM and have `gcp up` exit 1 with an error message naming the problem.
- **SEC-73** The gcp-vm plugin shall keep the run's SSH keys, the VM's host keys and the broker's log as the run's entries of the plugin data service (DATA-01), readable by the user alone (DATA-12), and remove them in the run's exit hook.
