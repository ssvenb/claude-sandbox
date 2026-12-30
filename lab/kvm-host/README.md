# What 056 to 064 share: a host with KVM, real or emulated

No experiment of its own. The engineer's sandbox has the fault of [#588](https://github.com/ssvenb/claude-sandbox/issues/588) itself: its `/dev/kvm` is `nobody:nogroup`, and opening it is denied. CI runs nothing under `lab/` (CI-22).
So the experiments ran on an **emulated host**, and each can be run on a real one by one command.

## On a real host (what still waits for it)

On a machine with KVM and the sandbox installed, as the sandbox's user, who may use `sudo`:

```bash
lab/kvm-host/on-kvm.sh
```

It runs 056, 057, 058, 059, 061, 063 and 064 one after the other (not timed on a real host; 058 and 063 take 10 minutes each at the least), and needs about 5 GB of memory to spare. Output: `lab/<experiment>/results/host.log`. It opens runs of its own on the installed sandbox,
under names that start with `lab-`, and removes them; the images `kvmlab-base`, `claude-sandbox-kvmlab` and `claude-sandbox-lab-dind` stay (`docker rmi` removes them).

## The emulated host

`./emulated.sh up`, `./emulated.sh run 056-device-by-group`, `./emulated.sh down`; made from nothing and tried so once, on 2026-12-30. It keeps one log, `results/emulated.log`, which each run writes anew. Debian 13 (kernel 6.12.122) in QEMU 10.0 **without** KVM. QEMU's emulated CPU has AMD's SVM with nested paging, so that kernel's own `kvm_amd` offers a real
`/dev/kvm`, `0660 root:kvm`. In it, installed as on any host: Docker 29.10.2, Sysbox 0.7.2 and the product by its own two installers, unchanged, with its published images of commit `3fe72bbc` (the web UI left out).

| It shows | It does not show |
|---|---|
| who may open the device, what the broker, the sandbox service, Docker, runc and Sysbox do | how long anything takes: it is about 15 times slower (`LAB_SLOW=15` lengthens what is waited for) |
| that QEMU with `-accel kvm` boots guests by the kernel's KVM | Intel's `kvm_intel`, or a real CPU's behaviour |
| the networks, on a host that is no container | the user's own host, its firewall and its load |

### Its crashes

The emulated host's kernel went down five times while guests ran. No guest or container was seen to do anything unusual before.

| | Setting of the emulated host | What ran | How it ended |
|---|---|---|---|
| 1 | as it comes | three guests at once | it reset itself, without a word |
| 2 | as it comes | the second of 056's starts, alone | `Kernel panic: corrupted stack end detected inside scheduler`, in a QEMU thread that had just left KVM ([trace](results/panic-2.log)) |
| 3 | `kvm_amd vgif=0` | two Debian guests, after 15 tiny ones had gone well | the same panic ([trace](results/panic-3.log)) |
| 4 | `vgif=0`, transparent huge pages off | a third guest starting beside two Debian ones | the same panic ([trace](results/panic-4.log)) |
| 5 | `vgif=0` | [064](../064-nested-kvm/README.md): a guest that runs KVM itself, about when it was to start a guest of its own | it reset itself, without a word |

Tried besides: with `kvm_amd npt=0` no guest boots; with all emulated CPUs in one thread a boot takes more than 100 s. Huge pages off was a guess at the cause; the fourth crash refuted it. In between, two Debian guests ran for more than 30 minutes without a crash, so most fell while a guest was starting. From then on
each probe ran alone, and was tried again where the host went down; the logs of such tries are kept as `results/emulated-cut-short-*.log`.

GRUB does not start Debian in there: it resets the guest, whatever CPU model the guest has. So Debian's own kernel and initrd are started by QEMU ([direct.sh](direct.sh)); disk, cloud-init and SSH are the image's.

**Inferred, not proven:** the emulated SVM is at fault, which GRUB's failure shows to be incomplete, and not KVM or the design. A run on a real host has to show that.

## Files

| File | What it is |
|---|---|
| [emulated.sh](emulated.sh), [setup.sh](setup.sh), [product.sh](product.sh), [direct.sh](direct.sh), [clean.sh](clean.sh) | the emulated host |
| [on-kvm.sh](on-kvm.sh), [run-on-host.sh](run-on-host.sh), [queue.sh](queue.sh) | the probes on a host; several in the emulated one |
| [image/](image), [image.sh](image.sh) | the VM container's image: QEMU 10.0, a tiny guest (Alpine's kernel, busybox, dropbear), Debian 13's cloud image in a layer |
| [cs.py](cs.py), [host.py](host.py), [debian.py](debian.py) | a client of the services' wire; a run of the lab's with its plugin's token; a Debian guest with its broker and agent |
| [vm.py](vm.py) | the program in the VM's container: receives or overlays, checks, makes the seed, starts QEMU |

Nothing of the product is imported; what of it is tested runs as it is.
**The stand-ins:** a run opened on the services as a driver opens one, with no agent, so that a registered container stands in for the agent's; the network `reached`, which the product does not have yet, made by the Docker broker's `network.create` and `network.connect`.
