# What 056 to 064 share: a host with KVM, real or emulated

No experiment of its own. The engineer's sandbox has the fault of [#588](https://github.com/ssvenb/claude-sandbox/issues/588) itself: its `/dev/kvm` is `nobody:nogroup`, and opening it is denied. CI runs nothing under `lab/` (CI-22).
So the experiments ran on an **emulated host**, and each can be run on a real one by one command.

## On a real host (what still waits for it)

> **Warning: the machine may go down.** The emulated host's kernel hung and crashed five times while VMs ran ([below](#its-crashes)), and the cause is **not proven** to be the emulator, though with KVM on a real CPU it did not come back. Save your work first, and use a machine that may crash, not one that others work on.

On such a machine, with KVM and the sandbox installed, as the sandbox's user, who may use `sudo`:

```bash
lab/kvm-host/on-kvm.sh
```

It says the same, asks (`YES=1` answers), and runs 056, 057, 058, 059, 061, 063, 073 and 074 one after the other (not timed on a bare host; 058, 063 and 073 take 10 minutes each at the least; 064, nested KVM, is not among them: the user decided against it). 059 and 061 it runs twice, by the image's boot loader and with `LAB_DIRECT=1` (`results/host-direct.log`). It needs about 5 GB of memory to spare. Output: `lab/<experiment>/results/host.log`.
It has not been run on a bare host yet.

**What it makes, and what stays:**

| | When it goes |
|---|---|
| runs of its own on the installed sandbox, with their containers (`lab-…`) and volumes; networks `lab-reached…` and `lab-agents-…`; SSH keys made for the tests | after each experiment, however it ended (`run-on-host.sh` calls [clean.sh](clean.sh)). Each is noted by its exact name in `/tmp/kvmlab-<uid>` before it is made, and only what is noted is removed. If the machine crashed: `lab/kvm-host/clean.sh`; if `/tmp` is empty after its boot, remove such containers and networks by hand |
| the images `kvmlab-base`, `claude-sandbox-kvmlab`, `claude-sandbox-lab-dind`, about 2.5 GB | `lab/kvm-host/clean.sh --images` |
| what they were built from: `alpine:3.22`, `debian:trixie-slim`, `docker:29-dind`, and the layers of the builds, in Docker's build cache | **stays**, as other builds may use it; `docker builder prune` empties the whole cache, not the lab's part alone |

## The emulated host

`./emulated.sh up`, `./emulated.sh run 056-device-by-group`, `./emulated.sh down`; made from nothing and tried so once, on 2026-12-30. It keeps one log, `results/emulated.log`, which each run writes anew. Debian 13 (kernel 6.12.122) in QEMU 10.0 **without** KVM. QEMU's emulated CPU has AMD's SVM with nested paging, so that kernel's own `kvm_amd` offers a real
`/dev/kvm`, `0660 root:kvm`. In it, installed as on any host: Docker 29.10.2, Sysbox 0.7.2 and the product by its own two installers, unchanged, with its published images of commit `3fe72bbc` (the web UI left out).

| It shows | It does not show |
|---|---|
| who may open the device, what the broker, the sandbox service, Docker, runc and Sysbox do | how long anything takes: it is about 15 times slower (`LAB_SLOW=15` lengthens what is waited for) |
| that QEMU with `-accel kvm` boots guests by the kernel's KVM | Intel's `kvm_intel`, or a real CPU's behaviour |
| the networks, on a host that is no container | the user's own host, its firewall and its load |

### Its crashes

The emulated host's kernel went down five times while guests ran, and **before at least four of them something had gone wrong already** (its own records: [timeline.log](results/timeline.log)):

| | Setting | What ran | What went wrong before | How it ended |
|---|---|---|---|---|
| 1 | as it comes | three guests | nothing seen; the last guest had started about a second before the last line of the journal | it reset itself, without a word |
| 2 | as it comes | [056](../056-device-by-group/README.md)'s second start, alone | **the guest hung for about 11 minutes** (658 s from KVM's line for it to the panic; other starts took 15 to 44 s). The host's journal has no line of that time, where it was otherwise never silent for more than 11 s with the sandbox up: so perhaps the whole host hung; silence alone is weak evidence, as the machine with KVM was silent for 346 s while a probe only waited | `Kernel panic: corrupted stack end detected inside scheduler`, in a QEMU thread that had just left KVM ([trace](results/panic-2.log)) |
| 3 | `kvm_amd vgif=0` | two Debian guests, 2 to 3 minutes into their boot, after 15 tiny ones had gone well | **one guest had restarted by itself** 17 s before | the same panic ([trace](results/panic-3.log)) |
| 4 | `vgif=0`, transparent huge pages off | a tiny guest beside a Debian one that had just started | **the tiny guest gave no sign of life** for about half a minute, where one takes 4 to 15 s | the same panic ([trace](results/panic-4.log)) |
| 5 | `vgif=0` | [064](../064-nested-kvm/README.md): a guest in a guest | **the inner guest had run for 8 minutes** without a result | it reset itself, without a word |

An earlier version of this page said that nothing unusual was seen before, and named only the crashes. That was wrong: the hang of 2 stood in the log of the serial console when the panic was read.

Tried besides: with `kvm_amd npt=0` no guest boots; with all emulated CPUs in one thread a boot takes more than 100 s. Huge pages off was a guess at the cause; the fourth crash refuted it. In between, two Debian guests ran for more than 30 minutes without a
crash. From the fifth on each probe ran alone, and was to be tried again where the host went down; the logs of runs that were cut short are kept as `results/emulated-cut-short-*.log`.

**The cause is not known.** With KVM on a real CPU neither the hangs nor the crashes came back (below), which makes the emulated SVM the likeliest cause. It is not proof.

### GRUB needs a graphics device

Debian's GRUB resets the machine again and again where QEMU gives it no graphics device, and `-nodefaults`, with which these VMs start, gives none. An earlier version of this page took that for a fault of the emulated SVM. **That was wrong**: it is the same without any
KVM, and with `-device VGA` Debian boots ([grub-vga.sh](grub-vga.sh), [its output](results/grub-vga.log)). `vm.py` now gives the VM one. The runs of 2026-12-30 had the image's own kernel started by QEMU instead; those of 2026-12-31 say which way
they took. `LAB_DIRECT=1` chooses it, on any host: the kernel and initrd lie in the VM container's image, whose build takes them out of Debian's (until 2026-12-31 a script did that in the emulated host; the files are the same, byte for byte).

## The machine with KVM

On 2026-12-31 the engineer's sandbox was given `/dev/kvm`, for one start of a VM at a time (#588). `KVM=1 ./emulated.sh up` makes the same host as above, with `-accel kvm -cpu host`: an Intel CPU (Haswell, `kvm_intel`), with nesting on, so that the machine's own
`/dev/kvm`, `0660 root:kvm`, is the real CPU's. Six CPUs, 6 GiB (9 GiB at first), Debian's kernel 6.12.122, the same product. `KVM=1 ./emulated.sh run EXPERIMENT` writes `results/kvm-vm.log`.

**It is no bare host.** The user's host is a VM itself, our machine a VM in it, and a broker's VM in our machine one layer deeper than it would be on the user's host:

| | Does the extra layer weaken a result? |
|---|---|
| who may open the device, what Docker, runc, Sysbox and the sandbox do, the networks, address space | no |
| a time that was met | no: each access to a device costs far more here, so a host with a layer less is faster, other things equal |
| a time that was missed | it decides nothing about a host. At a broker's VM's own depth our machine had SSH up 23.7 s after QEMU's start, by GRUB ([log](results/one-level-up.log)) |
| that nothing hangs or crashes | a little: the kernel that ran the guests was our machine's, not the user's |

**No guest hung and no kernel went down** in 103 starts of a VM there. Four QEMUs did end, all in the control of [073](../073-qemu-limit-one-arena/README.md), which limits their address space: three by that limit, as they said themselves, and **one, after 83 s of load, for a reason that was not recorded**; the limit is likely, as a repeat ended by it. The machine itself was killed once, on 2026-12-31 at 14:32 UTC, by the kernel of the shared host, which had run out of memory ([record](results/kvm-vm-oom.log)): it had been given 9 GiB. That was
no crash of a guest's making. It was started again with 6 GiB from the same disk.

## Files

| File | What it is |
|---|---|
| [emulated.sh](emulated.sh), [setup.sh](setup.sh), [product.sh](product.sh), [clean.sh](clean.sh) | the emulated host |
| [on-kvm.sh](on-kvm.sh), [run-on-host.sh](run-on-host.sh), [queue.sh](queue.sh) | the probes on a host; several in the emulated one |
| [image/](image), [image.sh](image.sh) | the VM container's image: QEMU 10.0, a tiny guest (Alpine's kernel, busybox, dropbear), Debian 13's cloud image in a layer |
| [cs.py](cs.py), [host.py](host.py), [debian.py](debian.py) | a client of the services' wire; a run of the lab's with its plugin's token; a Debian guest with its broker and agent |
| [vm.py](vm.py) | the program in the VM's container: receives or overlays, checks, makes the seed, starts QEMU |

Nothing of the product is imported; what of it is tested runs as it is.
**The stand-ins:** a run opened on the services as a driver opens one, with no agent, so that a registered container stands in for the agent's; the network `reached`, which the product does not have yet, made by the Docker broker's `network.create` and `network.connect`.
