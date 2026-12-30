# The machine of 050 to 055

Not an experiment: the virtual machine in which they run, and why there ([050](../050-open-internet-proxy/README.md#the-machine)).

1. `./up.sh prepare`, then `./up.sh`: the machine, with KVM or not at all. Wait until `./v uptime` answers.
2. `./v 'cat > setup.sh; sudo bash setup.sh' < setup.sh`, then the same with `setup2.sh`: Docker, then Sysbox 0.7.2 (sha256 `50cde0e1124c2f028792ca66ab6b3949730ec38768dca1ef93d669802275ddd9`, as its release states). `setup2.sh` pulls `alpine:3.22`.
3. Copy the experiments in: `tar -C .. --exclude results -cf - 05* | ./v 'mkdir -p lab && tar -C lab -xf -; for d in lab/05*; do mkdir -p $d/results; done'`.
4. Build the images from an experiment's `Dockerfile.driver` and `Dockerfile.agent` as `stand.sh` names them (its `stand_images` does it at the first run; the driver took 3 minutes on 8 cores).
5. `queue.sh DIR…` in the machine runs experiments one after the other: **one at a time**, they share the gateway's port. `clean.sh` and `stop.sh` remove **every** container and volume in the machine. `./fetch DIR` brings a run's `results/` back.

`up.sh` puts together what was typed by hand on 2026-12-30; with KVM it has not run yet. With emulation, 6 GB for the guest was too much for the sandbox (killed for memory); 4 GB was enough.
