**Feasibility:** open

# How the agent says which image the VM boots

The user's question of 2026-12-30: best would be a URL, `kvm up --image URL`. Code at `3fe72bbc`; [sources](../sources.md) accessed 2026-12-30.
It assumes shape V, [the VM in a container of its own](01-device-and-container.md#two-shapes-of-the-broker).

## Recommendation

**Decided by the user so (2026-12-30):** `kvm up --image URL|FILE`, fetched by the `kvm` command in the agent's container, with a default image from the project's settings. The command was `vm` in the question; [its name](05-changes.md#the-commands-names) was decided a day later.

**`kvm up --image URL`, fetched by the `kvm` command in the agent's own container and streamed through the broker to the VM's container.** Beside it a default image
that the project can set. The same command takes a file.

```
kvm up                                        the project's image (Debian 13 by default)
kvm up --image https://…/disk.qcow2 [--sha256 HEX]
kvm up --image ./disk.qcow2                   a file of the agent's; "-" reads standard input
      [--user-data FILE] [--iso URL|FILE] [--uefi]
```

- **The network question answers itself.** The agent's own process makes the request, with the agent's proxies, certificates, VPN and logins. It cannot
  reach more than the agent, and no list of hosts, redirect check or address filter is needed.
- **URL and file are one code path**, so option (b) comes for free.
- **Its price:** the bytes take a longer way, and a second run fetches the same URL again.

```mermaid
flowchart LR
  web(("URL")) -- "agent's network, proxies, certificates" --> vmc["kvm, in the agent's container"]
  vmc -- "stream, secret of SBX-39" --> b["broker: passes it on, reads nothing of it"]
  b --> h["VM container: size, SHA-256, header check, then QEMU"]
```

## The options

| | Who fetches, over which network | Reaches more than the agent? | Kept across runs | Cost to build |
|---|---|---|---|---|
| **a1. URL, fetched by `kvm`** | the agent's container | **No, by construction** | no | small: a download and an upload in `bin/kvm`, a stream in the broker |
| a2. URL, fetched by the broker | the plugin's process: the run's own network and its way out | **Yes**: every service's port, and `host.docker.internal` (NET-01, NET-09). It would need address filters that hold against redirects and DNS answers that change | possible | medium, and a lasting risk |
| a3. URL, fetched in the VM's container | its own outbound network | No more than the guest reaches anyway; but **less** than the agent: no VPN, none of its certificates | no | small to medium |
| b. A shared directory | nobody; the agent writes to a volume both mount | No | no | small: `plugin_volume` with `pass_volume`. But the agent can change the file while QEMU reads it, so it must be copied first |
| c. A list or default in the settings | Docker's build of the VM's image, from the host | Yes, but **the user** chose the URL, not the agent | **yes**, as a layer of the image | small: `ADD --checksum` in the recipe (dockerfile) |
| **d. c as the default, a1 for the rest** | as above | No | the default, yes | a1 + c |

- **An agent's URL must never go into an image build** (c with the agent's input): the build runs on the host's network, and its result is shared by all runs.
- **There is no list of allowed hosts to respect today.** The agent has an open way out (NET-04). If one comes, a1 follows it without a change.
- **a3 is not needed as a fallback.** Streaming ran at 254 to 261 MB/s, where 100 were asked for ([059](../../../lab/059-streamed-image/README.md), in a nested Docker on one machine).

## Formats

| Format | Taken | How |
|---|---|---|
| qcow2 | yes | after the header check below; the format is always named to QEMU, never guessed |
| raw | yes | only where the agent says `--format raw`, or the file has no known header |
| cloud images | yes: these are qcow2 or raw with cloud-init | the default way in |
| ISO | yes, `--iso`, as a read-only CD beside an empty disk | an installer needs `kvm console`, or a user-data the installer reads |
| vmdk, vhdx, vdi, compressed files | no | the agent converts them itself; `qemu-img` stays in its image. Nova refuses most vmdk kinds too (nova) |

## The login

| Image | How the agent gets in |
|---|---|
| With cloud-init | A seed disk labelled `CIDATA` (cloud-init-nocloud), made by the broker: the user `agent` with sudo, its key, the VM's host key. The agent's `--user-data` goes beside it; the broker's part goes in as vendor-data, over which user-data has the last word (cloud-init-vendor). An agent that overrides it locks out only itself |
| Without cloud-init, with SSH | the image's own login. `kvm up` returns once port 22 answers. The host key is not known beforehand, so `ssh` takes the first one; the path to it is the sandbox's own networks |
| Without SSH | `kvm console`, `kvm connect <port>`; `kvm up --no-wait` |

## Checks and limits

In the VM's container, in this order, by a small program that starts QEMU at the end:

1. **Size and time while receiving**: at most `imageGb` (10 proposed); ended after 60 s without a byte, or 30 minutes in all. A free-space check first: the volumes have no quota.
2. **SHA-256** over the bytes received. With `--sha256` a mismatch ends it **before anything parses the file**. Without it, `kvm up` prints the sum. The sum
   guards against a wrong or changed download, not against the agent.
3. **Header check of a qcow2**, in our own few lines: no backing file (offset 8 is 0) and no external data file (incompatible-feature bit 2 is off) (qcow2),
   and **no snapshot** (the count at offset 60 is 0). A crafted image with 65536 snapshots passed the other checks after about 24 s of CPU time; none of the three cloud images has one ([060](../../../lab/060-hostile-images/README.md)). The first two made
   servers hand out their own files (CVE-2024-32498; `json:` names in CVE-2024-4467). Nova refuses both as well (nova).
4. **Virtual size** at most `diskGb`, read by `qemu-img info` with limits on CPU time and memory. Nova uses 30 s and 2 GiB (nova). Its answer is looked at for
   a backing or data file once more: in 060 this caught one that the header check let through.
5. **Enlarge the disk** to `diskGb`, after the checks: a streamed image keeps its own virtual size, 3 GiB for Debian's (059). Either `qemu-img resize`, or an overlay of that size as the default image has. Not tried for a streamed image.
6. **QEMU** with the format named and `backing: null` (qemu-blockdev), and `RLIMIT_FSIZE`, so that no file outgrows its limit.

## The risk of an untrusted image

- **The parser's risk adds little here** (inference, confidence medium). The agent is root in the guest anyway and can feed QEMU's virtual devices what it likes. A bad image is one
  more way to the same place.
- **What bounds it is where it happens.** The VM's container has no token, no service, no other run's files. A file that a crafted image makes QEMU read is a file of that container.
- **In the broker's process (shape P) it would be serious**: the same bug reads the plugin's token. The broker must pass the bytes on and never open them.
- **What stays:** a break-out of QEMU lands outside Sysbox's user namespace, beside `/dev/kvm`, as an unprivileged user without capabilities. Converting in another container without
  the device would not change that, since the guest reaches KVM all the same.

## Caching, disk space and poisoning

| Kept | Where | Poisoning | Disk |
|---|---|---|---|
| The default image | a layer of `claude-sandbox-kvm:<hash of the recipe>`; each VM writes to an overlay of its own | None: the user chose it, its checksum is in the recipe, and containers cannot change a layer | once for the host: 437 MB for Debian 13 (debian-image) beside QEMU's packages (over 110 MB installed, read here) |
| An agent's image | the plugin's volume of the run (SBX-37), named after the sum **we** computed | Within one run at most. No other run can mount it (SBX-42) | `imageGb` for each image. The broker cannot mount the volume, so the program in the VM's container removes its disk as it ends, and what a killed one left as it starts. At a run's end the containers go at once, so the rest stays **until the run is deleted for good** (SBX-37) |
| An agent's image, for all runs | **not built** | It would need a sum computed on the trusted side, never the one the agent claims, and read-only mounts | would need a new kind of volume in the core, and a clean-up |

**Between brokers nothing is shared**, so no lock and no poisoning. If repeated downloads prove a nuisance, the project's setting `image` is the answer: what a project
always needs becomes its default, cached for everyone.

**Open:** which program removes old `claude-sandbox-kvm` images after an update. INST-135 and INST-136 cover the sandbox's own; VS Code's image has the same gap.

## Assumptions

| ID | Status | |
|---|---|---|
| ASM-89, a streamed image boots, in time | inconclusive | it arrives unchanged and boots; the login took 133 s against 120, on a host about 15 times slower ([059](../../../lab/059-streamed-image/README.md)) |
| ASM-90, hostile images are refused or bounded | doable | for 15 crafted images, in the engineer's sandbox ([060](../../../lab/060-hostile-images/README.md)) |
| ASM-93, the default image from a layer with an overlay on the volume | inconclusive | two VMs at once, base unchanged, about 30 MB each; the login took 144 and 153 s against 60, on the same slow host ([061](../../../lab/061-default-image-overlay/README.md)) |
