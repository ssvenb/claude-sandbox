# The machine of 050 to 055

Not an experiment: the virtual machine in which they run, and why there ([050](../050-open-internet-proxy/README.md#the-machine)). Debian 13 (kernel 6.12.122), Docker 29.10.2, Sysbox 0.7.2, 6 CPUs, 6 GB, with KVM.

1. `./up.sh prepare`, then `./up.sh`: it starts with KVM or not at all (`EMULATE=1`: software emulation, about 15 times slower, and 4 GB at most in a sandbox of 12). Wait until `./v uptime` answers.
2. `./v 'cat > setup.sh; sudo bash setup.sh' < setup.sh`, then the same with `setup2.sh`: Docker, then Sysbox (sha256 `50cde0e1124c2f028792ca66ab6b3949730ec38768dca1ef93d669802275ddd9`, as its release states).
3. `./v 'cat > queue.sh' < queue.sh`, `./v 'mkdir -p lab/050-open-internet-proxy/results'` and so on for each experiment.
4. A GitHub token for 050 in `~/.ghtok` of the machine.
5. `./start "050-open-internet-proxy T=60" "052-gateway-restarts"`: copies experiments in and runs them **one after the other**, as they share the gateway's port. `T` is the longest a command in a sandbox may take. Output: `~/<experiment>.out`.
6. `./fetch DIR` brings a run's `results/` back. `clean.sh`, in the machine, removes **every** container and volume there.

The first run builds the images; the driver took about 12 minutes there, 3 on 8 cores outside.
