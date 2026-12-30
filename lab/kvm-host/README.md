# What 056 to 064 share: a host with KVM, real or emulated

No experiment of its own. The engineer's sandbox has the fault of [#588](https://github.com/ssvenb/claude-sandbox/issues/588) itself: its `/dev/kvm` is `nobody:nogroup`, and opening it is denied. CI runs nothing under `lab/` (CI-22).
So the experiments ran on an **emulated host**, and each can be run on a real one by one command.

## On a real host (what still waits for it)

On a machine with KVM and the sandbox installed, as the sandbox's user, who may use `sudo`:

```bash
lab/kvm-host/on-kvm.sh
```

It runs 056, 057, 058, 059, 061, 063 and 064 one after the other, about 45 minutes, 20 of them the two 10-minute runs, and needs about 5 GB of memory to spare. Output: `lab/<experiment>/results/host.log`. It opens runs of its own on the installed sandbox,
under names that start with `lab-`, and removes them; the images `kvmlab-base`, `claude-sandbox-kvmlab` and `claude-sandbox-lab-dind` stay (`docker rmi` removes them).

## The emulated host

`./emulated.sh up`, `./emulated.sh run 056-device-by-group`, `./emulated.sh down`. Debian 13 (kernel 6.12.122) in QEMU 10.0 **without** KVM. QEMU's emulated CPU has AMD's SVM with nested paging, so that kernel's own `kvm_amd` offers a real
`/dev/kvm`, `0660 root:kvm`. In it, installed as on any host: Docker 29.10.2, Sysbox 0.7.2 and the product by its own two installers, unchanged, with its published images of commit `3fe72bbc` (the web UI left out).

| It shows | It does not show |
|---|---|
| who may open the device, what the broker, the sandbox service, Docker, runc and Sysbox do | how long anything takes: it is about 15 times slower (`LAB_SLOW=15` lengthens what is waited for) |
| that QEMU with `-accel kvm` boots guests by the kernel's KVM | Intel's `kvm_intel`, or a real CPU's behaviour |
| the networks, on a host that is no container | the user's own host, its firewall and its load |

## Files

| File | What it is |
|---|---|
| [emulated.sh](emulated.sh), [setup.sh](setup.sh), [product.sh](product.sh) | the emulated host |
| [on-kvm.sh](on-kvm.sh), [run-on-host.sh](run-on-host.sh), [queue.sh](queue.sh) | the probes on a host; several in the emulated one |
| [image/](image), [image.sh](image.sh) | the VM container's image: QEMU 10.0, a tiny guest (Alpine's kernel, busybox, dropbear), Debian 13's cloud image in a layer |
| [cs.py](cs.py), [host.py](host.py), [debian.py](debian.py) | a client of the services' wire; a run of the lab's with its plugin's token; a Debian guest with its broker and agent |
| [vm.py](vm.py) | the program in the VM's container: receives or overlays, checks, makes the seed, starts QEMU |

Nothing of the product is imported; what of it is tested runs as it is.
**The stand-ins:** a run opened on the services as a driver opens one, with no agent, so that a registered container stands in for the agent's; the network `reached`, which the product does not have yet, made by the Docker broker's `network.create` and `network.connect`.
