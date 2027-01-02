# Architecture of `plugins/virtualization`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## The KVM broker

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  agent["agent's container:<br/>kvm, ssh kvm"] -- "R-agent, with the<br/>secret of SBX-39" --> broker["KVM broker:<br/>the plugin's token, no device"]
  broker -- "R-own" --> services["services"]
  broker -- "their isolated network,<br/>with the broker's secret" --> vm["VM's container:<br/>QEMU, /dev/kvm, no token"]
  vm -. "outbound network<br/>of its own" .-> net(("internet"))
```

| Part | Is | Does |
|---|---|---|
| `kvm` | a command on the agent's PATH | fetches an image itself, with the agent's own reach; the `ProxyCommand` of `ssh kvm` |
| KVM broker | one process for a run (`run.start_process`, SBX-38, SBX-39) | registers the VM's container, makes the keys and the seed, relays SSH, copies an image's bytes unread |
| VM's container | `register_container`: `features: ["kvm"]`, `unprivileged`, `cleanup`, `outbound`, `reached` the broker, `user` the user's uid with the device's group (lab/056); one name for the run | a program of the plugin's: receives and checks the image, starts QEMU, ends with it |
| `claude-sandbox-kvm` | its image, built from a recipe through the runtime port; old ones go by SBX-63 | QEMU, that program, the project's image as a layer, the default image's kernel and initrd |

## A VM's life

```mermaid
sequenceDiagram
  participant A as agent
  participant B as KVM broker
  participant D as plugin data
  participant V as VM's container
  A->>B: kvm up
  B->>D: claim vms/RUN_ID (VIRT-25, VIRT-41)
  B->>D: list the claims, drop those of closed runs, count the rest
  alt over hostVms
    B->>D: withdraw the claim, pause, try twice more
    B-->>A: refused
  else room
    B->>V: register_container, one connection for the VM's life
    B->>V: the image
    V->>V: check it, start QEMU
    B-->>A: ready
  end
  alt kvm down, or idle for idleMinutes (VIRT-42, VIRT-43)
    B->>V: end QEMU
  else the connection is gone for 20 s (VIRT-38)
    V->>V: ends QEMU itself
  end
```

| Ends | Who cleans up |
|---|---|
| the broker's process | the host hook, which watches it, removes its claim |
| the session | the sandbox service removes all of it (SBX-14) |

## What is checked of an image

SEC-153, SEC-154, before QEMU starts:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  a["free space and size, while it arrives"] --> b["SHA-256"]
  b --> c["the header: backing file, external data file, snapshots"]
  c --> d["qemu-img info, its CPU time and memory limited:<br/>virtual size, backing and data file once more (lab/060)"]
  d --> e["QEMU, told the format and that there is no backing file"]
  e --> f["the disk enlarged to diskGb"]
```

| Boots | By |
|---|---|
| the plugin's own image | its kernel, started directly |
| an image of the agent's | its boot loader, with `-device VGA`; 300 s (lab/059, lab/061) |
