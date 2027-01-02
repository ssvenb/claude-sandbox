# Requirements of `plugins/virtualization`

What the virtualization plugin shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

It gives a run one virtual machine at a time on the host's KVM. One [sidecar](../../../src/services/sessions/spec/REQUIREMENTS.md#sidecars) runs the VM, starts when the agent asks for it and
ends with it; the agent has the actions `kvm_start`, `kvm_stop` and `kvm_status`.

## Settings

- **VIRT-16** The virtualization plugin shall have these settings:

| Setting | Scope | Is |
|---|---|---|
| `hostVms` | this machine | the VMs that all runs together may have at once; 2 |
| `cpus`, `memoryGb` | this machine | the CPUs and the GiB of memory of each VM; 2 and 4 |
| `idleMinutes` | this machine | after how long without an SSH connection a VM ends; 30, and 0 for never |
| `diskGb` | project | the GiB of each VM's disk; 20 |

## The VM

- **VIRT-20** When the agent asks for `kvm_start` and the run has no VM, the virtualization plugin shall start one with the CPUs and memory of the settings, a fresh disk and a way to the internet, and answer with its description once its SSH server answers.
- **VIRT-21** Where `kvm_start` is given `image`, a qcow2 file in `/workspace` that boots by BIOS and has an SSH server and cloud-init, the VM shall boot a copy of it, and else the plugin's own Debian 13 image.
- **VIRT-22** If the VM's SSH server does not answer within 120 s, or 300 s with an image of the agent's, then `kvm_start` shall fail with the last 20 lines of the VM's serial console, and the VM shall end.
- **VIRT-13** If the sidecar cannot open the host's `/dev/kvm`, then `kvm_start` shall fail, naming it and the system's reason, and the session shall go on.
- **VIRT-25** The runs of the host shall never have more VMs at once than `hostVms`, those that are starting among them: if there is no place, then `kvm_start` shall fail, saying so and that the agent may ask again later. (PoC: lab/062-claims-limit)
- **VIRT-29** When the agent asks for `kvm_status`, the virtualization plugin shall answer with the VM's state, image, CPUs, memory and disk and since when no SSH connection to it is open, or, where there is none, why the last one ended.
- **VIRT-31** The agent shall reach the VM with `ssh kvm`, `scp` and `rsync` as the user `agent`, who has `sudo`, without a key in its container: the sidecar takes the connection and logs in to the VM with a key that it made for it.

## The VM's end

- **VIRT-28** When `kvm_stop` is asked for or the session ends, the VM shall be gone within 30 s, its disk and its copy of an image with it.
- **VIRT-42** When no SSH connection to the VM has been open for `idleMinutes`, the sidecar shall end the VM and itself, whatever runs in it.
- **VIRT-44** The virtualization plugin's briefing and the answer of `kvm_start` shall tell the agent after how many minutes without an open SSH connection the VM and its disk are gone, by the `idleMinutes` of this machine, or that it is never where that is 0, and that a process left running in it does not count, so that a long job needs a connection that stays open.
