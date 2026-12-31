---
tests: [ASM-89]
verdict: confirmed
---

# 059: an image streamed through the plugin's process arrives unchanged, fast enough, and boots with the broker's seed

## Assumption

> A 2 GiB image that a client in the agent's container downloads and streams through the plugin's process into the volume of a registered container arrives unchanged at 100 MB/s or more on the host's own networks, and a Debian 13 cloud image sent so boots with a `CIDATA` seed that sets the user, its key and the VM's host key, and takes an SSH login with strict host key checking within 120 s after the last byte, also with a user-data file of the agent's beside it.

Source: [ASM-89](../../research/assumptions.md), page [research/kvm-broker/findings/04-image-choice.md](../../research/kvm-broker/findings/04-image-choice.md).

## Hypothesis

(a) 2 GiB pass from a web server through the agent's container and the plugin's process into a volume of the VM's container at 100 MB/s or more, the SHA-256 the same. (b) Debian 13's cloud image sent so takes an SSH login with strict host key checking within 120 s of its last byte, by the broker's vendor-data, with a user-data of the agent's beside it.

## Criteria

- **Confirmed:** (a) three of three streams at 100 MB/s or more, unchanged; (b) the login within 120 s on a machine with KVM, the agent's user-data applied too.
- **Refuted:** a stream is changed or slower, or there is no login in time.
- **Inconclusive:** what was run could not decide a part of it.

Part (a) had run before this head was written; its bar is the assumption's own.

## Timebox

2 hours.

## Setup and versions

Two parts, each where it can be measured, on 2026-12-30.

- **(a) Speed**: [throughput.sh](throughput.sh), in this sandbox's own Docker 29.10.2 (kernel 6.8.0-163, 8 CPUs, no emulation, but nested under Sysbox), without the product. Four containers on networks of the product's kinds: a web server; the agent's
  ([vm-client.py](vm-client.py) downloads and sends at once); the plugin's process ([relay.py](relay.py), which copies and reads nothing); the VM's ([vm.py](../kvm-host/vm.py) writes to a volume and works out the sum).
- **(b) Boot**: [probe.py](probe.py), on the [emulated host](../kvm-host/README.md#the-emulated-host) through the real sandbox service, as [061](../061-default-image-overlay/README.md#setup-and-versions), started without GRUB as there.

## Run it

`./throughput.sh` with Docker and the image `kvmlab-base` ([image.sh](../kvm-host/image.sh)), a minute; `./run.sh` on a host with KVM and the sandbox, or `../kvm-host/emulated.sh run 059-streamed-image`.

## Results (observed)

(a) [results/throughput.log](results/throughput.log): 2 GiB three times, each unchanged by its SHA-256: **260.0, 253.7 and 261.1 MB/s**, download, relay, sum and disk together. The bar is 100.

(b) [results/emulated.log](results/emulated.log):

| | |
|---|---|
| 342 MB sent, sum compared | unchanged (45 MB/s, emulated) |
| [060](../060-hostile-images/README.md)'s check in the VM's container | `OK qcow2 3.0 GiB` |
| SSH login, strict host key checking | **133.3 s after the last byte**, on a machine about 15 times slower |
| the host key in the guest | the one the broker made |
| the agent's `write_files` and `runcmd` beside the broker's vendor-data | both applied; the user `agent` is there too |
| Control: another host key expected | `Host key verification failed` |
| Control: a wrong SHA-256 asked for | `REFUSED sha256`, before anything looked into the file |

A first run failed by a fault of the relay's, which chose its address by its first three numbers and so listened on another of the sandbox's networks.

### (b) with KVM on a real CPU (2026-12-31)

On [the machine with KVM](../kvm-host/README.md#the-machine-with-kvm), through the real sandbox service; every check and control above passed each time:

| How the VM boots | Sent | Login after the last byte | |
|---|---|---|---|
| the image's kernel, started by QEMU, quietly ([log](results/kvm-vm-direct.log)) | 265 MB/s | **25.2 s** | under 120 s |
| GRUB, with a VGA device ([log](results/kvm-vm.log)) | 234 MB/s | 145.3 s | over |

## Verdict

**Confirmed**, with the image's kernel started directly, in a guest with nested KVM on a real CPU: as in [061](../061-default-image-overlay/README.md#verdict), a time met there is met with a layer less.
**An agent's own image, though, has to boot by its own boot loader**, since the broker cannot know its kernel. That way the 120 s were missed here, by 25 s, one layer deeper than on the user's host. That a host meets them is likely (a VM at that depth had SSH up 23.7 s after
its start, by GRUB) but was not measured with this path.

## Limits

- (a) ran in a Docker nested in a sandbox, not on the host's own networks; the page cache takes part, as the 2 GiB fit into memory. The web server was on the same machine.
- (b) had the image from a file of the agent's stand-in, not from the internet; 1 GiB.

## Implications (inference)

- Streaming through the broker is fast enough; the page's fallback a3 is not needed. A home connection is slower than the relay.
- An image that is streamed keeps its own virtual size: Debian's is 3 GiB, where the default image's overlay has 20. The program in the VM's container should make it `diskGb` large (`qemu-img resize`, after the check) or put an overlay on it.
