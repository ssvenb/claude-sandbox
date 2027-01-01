# Requirements of `plugins/gcp-vm`

What `plugins/gcp-vm` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### gcp-vm

The gcp-vm plugin gives a sandbox one Compute Engine VM with nested KVM on, on demand. The agent
starts it with its `start` tool (over `gcp up`) and reaches it with `ssh gcp`, which a broker in a
container of its own beside the sandbox relays. The broker creates the VM as a `gcp-service-account`
authentication that never enters the container. It deletes the VM on `gcp down`, after 5 minutes
with no connection and none of the agent's processes in it, and when the run ends; Google deletes
it 5 hours after it started, whatever happens to the host. While the project's quota has no room,
the `status` tool says so, and says when it has room again.

- **VM-01** The gcp-vm plugin shall be off by default and available for any agent.
- **VM-99** The gcp-vm plugin shall install an `ssh` client in the image where the image has none.

#### VM and agent tools

- **VM-50** Where the gcp-vm plugin is enabled, the broker shall keep at most one Compute Engine VM for the run at a time, created with nested virtualization on (`/dev/kvm` works in it).

```json
{ "plugins": { "gcp-vm": { "enabled": true, "machineType": "n2-standard-4" } } }
```

- **VM-51** The gcp-vm plugin shall take `machineType` (default `n2-standard-4`), `diskSizeGb` (default 50), `image` (VM-95) and `briefing` from the project's settings, and `auth`, `region`, `project` (default: the `auth` authentication's `project`, else the project in its `serviceAccount`'s address), `network` (default `default`), `subnetwork` and `vmAuth` from the project group's settings (`groups/<name>.json`).

```json
{ "plugins": { "gcp-vm": { "auth": "vms", "region": "europe-west4", "project": "my-sandbox-vms",
                           "vmAuth": "vm-image-reader" } } }
```

- **VM-128** The gcp-vm plugin shall declare the authentication type `gcp-service-account` (AUTH-12), which `.plugins["gcp-vm"].auth` and `.vmAuth` name, with the fields `serviceAccount`, the account whose tokens the sandbox mints, and, optional, `project` and `credentialFile` (an uploaded Google credential that needs nothing of the host, a key of the service account say, used in place of the sandbox's own identity: AUTH-38, AUTH-43).
- **VM-52** The gcp-vm plugin shall give the agent `gcp-vm` MCP tools `start` and `status`.
- **VM-53** When the agent calls `start` while no earlier start runs and the broker says that the run has no VM, the gcp-vm plugin shall run `gcp up` in the background and return at once, saying that the VM is starting.
- **VM-109** When the agent calls `start` while an earlier start still runs, or the broker says that the run has its VM, the gcp-vm plugin shall start nothing and say that the VM is starting (an earlier start runs), or else that it is up.
- **VM-127** If the agent calls `start` or `status` while no earlier start runs and the broker does not answer, then the gcp-vm plugin shall start nothing and return an error saying that the broker did not answer.
- **VM-54** When the agent calls `status`, the gcp-vm plugin shall say that the VM is still starting (with the seconds so far) while an earlier start runs, and otherwise that the VM is up (with what `gcp status` says of it), that there is none, or why the last start failed.
- **VM-66** While the last start failed for lack of quota (`gcp up` exited 3), when the agent calls `status` and the broker says that the run has no VM, the gcp-vm plugin shall run `gcp quota` and say either that there is room and to call `start` again, or that there is still none and to call `status` again in about a minute.
- **VM-110** While the last start failed for lack of room in every zone (`gcp up` exited 4), when the agent calls `status` and the broker says that the run has no VM, the gcp-vm plugin shall say to call `start` again in a few minutes.
- **VM-55** The gcp-vm plugin shall let the agent reach the VM with `ssh gcp` (and `scp`, `rsync -e ssh`) as the user `agent`, with sudo.
- **VM-56** The gcp-vm plugin shall describe what the VM is, how it is reached and how long it lives in the `start` and `status` tools' descriptions, not in the agent's briefing.
- **VM-57** Where the project's `briefing` setting is set, the gcp-vm plugin shall add its words to both tools' descriptions.

#### Broker

- **VM-58** When a run starts that none of VM-111..VM-115 has stopped, the gcp-vm plugin shall start one broker for the run, in a container of its own outside the agent's (SBX-38, SBX-39), once a broker of the same run from before is gone (SBX-26), which sends its VM's deletion as it ends (VM-81).
- **VM-60** The gcp-vm plugin shall put a `gcp` command on the agent's PATH that asks the broker.
- **VM-111** If the authentication `auth` names has no `serviceAccount` of the form `…@….gserviceaccount.com`, then the run shall stop with an error message naming the authentication, before it starts the broker.
- **VM-112** If `region` is not a region's name (letters, a `-`, letters and then digits, as `europe-west4`), then the run shall stop with an error message saying to set it in the project group's settings, before it starts the broker.
- **VM-113** If neither `project`, the `auth` authentication's `project` nor its `serviceAccount`'s address (`…@<project>.iam.gserviceaccount.com`) gives the GCP project, then the run shall stop with an error message saying to set `project`, before it starts the broker.
- **VM-114** If the `auth` authentication's `credentialFile` is set but cannot be read, then the run shall stop with an error message saying to upload it again, before it starts the broker.
- **VM-115** If `vmAuth` is set and the authentication it names has no `serviceAccount` of the form `…@….gserviceaccount.com`, then the run shall stop with an error message naming the authentication, before it starts the broker.
- **VM-116** If the broker cannot obtain its Google access token, or Compute Engine refuses or cannot be reached when the broker looks for the run's VM from before (VM-84), then the broker shall exit during its start with an error message naming the cause.
- **VM-117** If the broker exits during its start, or it does not answer on its port 30 s after it started, then the run shall stop with an error message holding the broker's log.
- **VM-61** When the agent runs `gcp up` while the run has no VM, the broker shall create the run's VM `sandbox-vm-<RUN_ID>` and, once it is running and takes the broker's SSH login, have `gcp up` exit 0 with the VM's description.
- **VM-118** When the agent runs `gcp up` while the run has its VM, the broker shall create nothing and have `gcp up` exit 0 with the VM's description.
- **VM-119** If a VM `gcp up` created is not running within 5 minutes, stops before then, or takes no SSH login of the broker's within 5 minutes after it runs, then the broker shall delete it and have `gcp up` exit 1 with an error message saying which.
- **VM-62** When the agent runs `gcp quota`, the broker shall say whether one more VM fits in the project's quota now and, if not, which quota is full (the machine family's vCPUs, else `CPUS`; `CPUS_ALL_REGIONS`; `INSTANCES`; the boot disk's GB, `SSD_TOTAL_GB` for its `pd-balanced` type; `IN_USE_ADDRESSES`), exiting 0 when there is room and 3 when there is none.
- **VM-63** When the agent runs `gcp status`, the broker shall say what the VM is (its name, zone and machine type, when Google deletes it, its open `ssh gcp` connections and the seconds it has been idle), or that the run has none, exiting 0.
- **VM-64** When the agent runs `gcp down`, the broker shall delete the run's VM and wait until Compute Engine has deleted it (or found it gone), exiting 0; with no VM it shall delete nothing and exit 0.
- **VM-120** If Compute Engine fails to delete the VM on `gcp down`, then the broker shall keep the VM as the run's and have `gcp down` exit 1 with an error message naming Google's error.
- **VM-65** If `gcp up` finds no room in the quota (by its own check, or by Google refusing with `QUOTA_EXCEEDED`), then the broker shall leave no VM, say which quota is full and have `gcp up` exit 3.
- **VM-121** If Compute Engine refuses a call that `gcp up` or `gcp quota` makes, or cannot be reached, for a reason no other requirement of gcp-vm names, then the broker shall leave no VM it created in that call and have `gcp` exit 1 with an error message giving Google's message.
- **VM-122** If the broker does not answer at its address, then `gcp` shall exit 1 with an error message naming the address.

#### Zones

- **VM-67** The gcp-vm plugin shall run VMs in a `region`, not a zone: `gcp up` shall list the region's zones that are `UP` and try them in name order, creating the VM in the first with room for the machine type.
- **VM-123** If no zone of the region is `UP`, then `gcp up` shall create nothing and exit 1 with an error message naming the region, before its quota check.
- **VM-124** If no zone of the region offers the machine type, then `gcp up` shall create nothing and exit 1 with an error message naming the machine type, before it checks the quota.
- **VM-68** If creating the VM in a zone fails because the zone is out of the machine type (`ZONE_RESOURCE_POOL_EXHAUSTED`, a stockout, or the type not offered there), then the broker shall delete what it made there and `gcp up` shall try the next zone.
- **VM-69** If creating the VM in a zone fails for another reason (a permission, the quota, VM-119's time-outs), then the broker shall delete what it made there and `gcp up` shall try no other zone.
- **VM-70** If no zone of the region has room for the machine type, then `gcp up` shall exit 4 with an error message giving each zone's answer.
- **VM-71** The broker shall go to the VM's zone for `gcp down`, the idle watch and a resumed run.

#### Web UI

- **VM-72** While the broker has the run's VM, the web UI shall show a **VM** icon badge on the run's session window, its label in the window's extended view, and a **VM** chip with a server icon in its chat header; the badge and the chip shall go once the broker no longer has it.
- **VM-102** When the user clicks the **VM** badge on a session's window or the **VM** chip in its chat header, the web UI shall open the VM in the Google Cloud console.

#### SSH

- **VM-76** The `ssh gcp` connection shall go through `gcp proxy` as its `ProxyCommand`, which the broker relays over its port on the agent's network (SBX-39) to the VM's port 22.
- **VM-125** If `gcp proxy` runs while the run has no VM, or the VM's port 22 does not answer within 60 s, then `gcp proxy` shall exit 1 with an error message saying which (to run `gcp up` first, for no VM).
- **VM-77** The broker shall give the VM an external address and the network tag `claude-sandbox-vm`.

#### VM lifetime

- **VM-79** When no `ssh gcp` connection has been open and none of the agent's processes has been in the VM for 5 minutes, the broker shall delete the VM.
- **VM-80** While no `ssh gcp` connection is open, the broker shall log in with its own key once a minute and count the processes in the `agent` user's slice of the cgroup tree (all but its systemd manager), a login that fails counting none, so that a detached process (`nohup`, `tmux`) keeps the VM until it ends.
- **VM-126** When a login of VM-80's fails and Compute Engine reports the VM deleted or stopping (Google's 5 hours, VM-82), the broker shall no longer have it as the run's VM, deleting it where it still exists, so that the next `gcp up` creates a new one.
- **VM-81** When the run ends (the broker's container being stopped, SBX-38, or the broker finding within 10 s that its run is open no more), the broker shall send the VM's deletion and exit without waiting for Compute Engine to finish it.
- **VM-82** The gcp-vm plugin shall have Google delete the VM 5 hours after it started, whatever happens to the host (`scheduling.maxRunDuration` with `instanceTerminationAction: DELETE`).
- **VM-83** When a broker starts on the host, it shall delete the VMs labelled with this host and user whose run has no running broker (after a reboot, say).
- **VM-84** When a run is resumed and Compute Engine has its VM (found by an aggregated list by the run's label), the broker shall keep it as the run's VM where it is running and the run's SSH keys and the VM's host keys from its creation are still among the run's entries of the plugin data service (DATA-08), and delete it otherwise.
- **VM-85** The gcp-vm plugin shall create the VM's boot disk to be deleted with the VM.

#### VM service account

- **VM-86** The VM shall have no service account by default, so the agent has no Google identity in it.
- **VM-87** Where the group's `vmAuth` names a `gcp-service-account` authentication, the broker shall attach that authentication's `serviceAccount` (only that field is used) to the VM with the `cloud-platform` scope, so its IAM roles are the limit.

```json
"vm-image-reader": {"type": "gcp-service-account", "serviceAccount": "vm-image-reader@my-sandbox-vms.iam.gserviceaccount.com"}
```

- **VM-88** If Compute Engine refuses to attach the `vmAuth` service account (the broker lacking `iam.serviceAccounts.actAs` on it, or `compute.instances.setServiceAccount`), then the broker shall delete what it made, try no other zone and have `gcp up` exit 1 with an error message naming the account and the permissions the broker needs.

```bash
gcloud iam service-accounts add-iam-policy-binding vm-image-reader@my-sandbox-vms.iam.gserviceaccount.com \
  --role roles/iam.serviceAccountUser --member serviceAccount:sandbox-vms@my-sandbox-vms.iam.gserviceaccount.com
```

#### Setup and required permissions

- **VM-89** The gcp-vm plugin shall require, once per GCP project, a service account for the broker with the custom role below (or `roles/compute.instanceAdmin.v1`, which grants far more), `roles/iam.workloadIdentityUser` on it for the authentication's subject (AUTH-40), or an uploaded credential file for the authentication (AUTH-43), a firewall rule letting the host's address in on `tcp:22` to the tag `claude-sandbox-vm`, and a `gcp-service-account` authentication for it (e.g. `"vms": {"type": "gcp-service-account", "serviceAccount": "sandbox-vms@my-sandbox-vms.iam.gserviceaccount.com"}`). A GCP project of its own keeps the VMs' quota apart from everything else's.

```bash
gcloud iam service-accounts create sandbox-vms --project my-sandbox-vms
gcloud iam roles create sandboxVmBroker --project my-sandbox-vms --permissions \
  compute.instances.create,compute.instances.get,compute.instances.delete,compute.instances.list,\
compute.instances.setMetadata,compute.instances.setLabels,compute.instances.setTags,\
compute.instances.setServiceAccount,compute.instances.getGuestAttributes,compute.disks.create,compute.disks.delete,\
compute.projects.get,compute.regions.get,compute.zones.list,compute.machineTypes.get,compute.zoneOperations.get,\
compute.subnetworks.use,compute.subnetworks.useExternalIp
gcloud projects add-iam-policy-binding my-sandbox-vms --role projects/my-sandbox-vms/roles/sandboxVmBroker \
  --member serviceAccount:sandbox-vms@my-sandbox-vms.iam.gserviceaccount.com
gcloud iam service-accounts add-iam-policy-binding sandbox-vms@my-sandbox-vms.iam.gserviceaccount.com \
  --role roles/iam.workloadIdentityUser --member \
  principal://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/claude-sandbox/subject/vms
gcloud compute firewall-rules create sandbox-vm-ssh --project my-sandbox-vms --network default \
  --allow tcp:22 --target-tags claude-sandbox-vm --source-ranges "$(curl -s https://ifconfig.me)/32"
```

- **VM-90** The broker shall need exactly these permissions:

| Permission | For |
|------------|-----|
| `compute.instances.create`, `.setMetadata`, `.setLabels`, `.setTags`, `compute.disks.create` | `gcp up`: the VM, its SSH keys and guest attributes, its run and host labels, its network tag, its boot disk |
| `compute.instances.setServiceAccount` | `gcp up` with `vmAuth` |
| `compute.instances.getGuestAttributes` | `gcp up`: the VM's SSH host keys (SEC-70) |
| `compute.instances.get`, `compute.zoneOperations.get` | waiting for it to run; noticing it is gone |
| `compute.instances.delete`, `compute.disks.delete` | `gcp down`, idle, the run's end, the sweep (the boot disk goes with the VM) |
| `compute.instances.list` | the sweep, and finding a resumed run's VM (an aggregated list by label) |
| `compute.zones.list` | `gcp up`: which of the region's zones are `UP` (without it, every zone the region lists is tried) |
| `compute.projects.get`, `compute.regions.get`, `compute.machineTypes.get` | the quota check |
| `compute.subnetworks.use`, `compute.subnetworks.useExternalIp` | the VM's interface and its external address, with `network` or `subnetwork` alike |

- **VM-91** If Compute Engine refuses the broker the list of zones, then `gcp up` shall try, in name order, every zone the region lists.
- **VM-92** The gcp-vm plugin shall name every VM and its boot disk `sandbox-vm-<RUN_ID>`, so that the instance and disk permissions (`compute.instances.*` but `list`, and `compute.disks.*`) can be granted under an IAM condition; the other permissions (on operations, the region, the project, the subnetwork) are granted without one.

```
resource.name.extract("/instances/{name}").startsWith("sandbox-vm-") ||
resource.name.extract("/disks/{name}").startsWith("sandbox-vm-")
```

- **VM-93** The broker shall not require `compute.diskTypes.get` (the disk type is a URL in the request) nor `compute.networks.use` (only a legacy network without subnets would need it).
- **VM-94** Where a custom `image` in a project of your own is used, the broker's identity shall need `compute.images.useReadOnly` there; Google's public images grant it to everyone.
- **VM-95** The gcp-vm plugin shall use Debian 12 as the VM image by default.
- **VM-104** The gcp-vm plugin shall require the VM image to have systemd and Google's guest agent (which runs the startup script that installs the SSH keys, and publishes the VM's host keys as guest attributes).
- **VM-96** The gcp-vm plugin shall require a machine type that supports nested virtualization (N1, N2, N2D, C2, C3, …; not E2 or Arm).
- **VM-105** The gcp-vm plugin shall require the organization policy `constraints/compute.disableNestedVirtualization` not to be enforced.
- **VM-106** The broker shall log to the run's entry `broker.log` of the plugin data service (DATA-03), which is removed with the run's other entries (SEC-73).

## Logging

### When to log

- **LOG-23** When the gcp-vm plugin creates or deletes a VM, it shall log one info line naming the VM, its zone and the run's id.
