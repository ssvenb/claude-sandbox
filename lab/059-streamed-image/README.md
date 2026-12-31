---
tests: [ASM-89]
verdict: inconclusive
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

`./throughput.sh` with Docker and the image `kvmlab-base` ([image.sh](../kvm-host/image.sh)), a minute; `./run.sh` on a host with KVM and the sandbox, or `../kvm-host/emulated.sh run 059-streamed-image`. **On a host, `./run.sh` alone decides the 120 s.** The logs of 2026-12-31, each `KVM=1 LAB_LOG=<log> … ../kvm-host/emulated.sh run 059-streamed-image` with:

| Log | |
|---|---|
| `kvm-vm.log` | `LAB_SLOW=6` |
| `kvm-vm-no-serial.log` | `LAB_SLOW=6 LAB_SERIAL=none` |
| `kvm-vm-uefi.log`, `kvm-vm-uefi-no-serial.log` | `LAB_SLOW=6 LAB_UEFI=1`, the second with `LAB_SERIAL=none`; the package `ovmf` added to the image `kvmlab-base` |
| `kvm-vm-direct.log` | `LAB_DIRECT=1` |

`LAB_SLOW=6` waits six times as long for a login, and **makes the probe's check of the 120 s a remark, no FAIL**.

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

On [the machine with KVM](../kvm-host/README.md#the-machine-with-kvm), through the real sandbox service; every check and control above passed each time. The VM boots the streamed file:

| How | Login after the last byte | Log |
|---|---|---|
| **by the image's own boot loader (GRUB)**, with a VGA device | **145.3 s: over 120** | [kvm-vm.log](results/kvm-vm.log) |
| the same without a serial port, which most of its accesses to devices go to | 130.8 s: over | [kvm-vm-no-serial.log](results/kvm-vm-no-serial.log) |
| by its own boot loader under UEFI (OVMF) | 209.1 s: over | [kvm-vm-uefi.log](results/kvm-vm-uefi.log) |
| the same without a serial port | 165.3 s: over | [kvm-vm-uefi-no-serial.log](results/kvm-vm-uefi-no-serial.log) |
| *not the assumption's way:* a kernel and initrd that lay in the VM's container beforehand, started by QEMU over the streamed disk | 25.2 s | [kvm-vm-direct.log](results/kvm-vm-direct.log) |

342 MB were sent at 234 MB/s and more.

## Verdict

**Inconclusive for the 120 s alone.** The assumption is about an image that the agent sends, and the broker cannot know that image's kernel: it has to boot by its own boot loader. That way the limit was missed here in all four settings. It was measured in a guest with nested KVM on a real
CPU, one layer deeper than on the user's host, where each access to a device costs far more; so the miss decides nothing about a host. What speaks for a host: a VM at a broker's VM's own depth had SSH up 23.7 s after its start, by GRUB
([log](../kvm-host/results/one-level-up.log)). That is another image, and not this path. It waits for `./run.sh` on a host.

An earlier version of this page said "confirmed" by the 25.2 s. That was wrong: they are not of the assumption's way.

## Limits

- (a) ran in a Docker nested in a sandbox, not on the host's own networks; the page cache takes part, as the 2 GiB fit into memory. The web server was on the same machine.
- (b) had the image from a file of the agent's stand-in, not from the internet; 1 GiB.

## Implications (inference)

- Streaming through the broker is fast enough; the page's fallback a3 is not needed. A home connection is slower than the relay.
- An image that is streamed keeps its own virtual size: Debian's is 3 GiB, where the default image's overlay has 20. The program in the VM's container should make it `diskGb` large (`qemu-img resize`, after the check) or put an overlay on it.
