#!/usr/bin/env python3
"""ASM-87: the plugin's process (start_process) and the VM's container (register_container, `outbound`) on one isolated network, made as a stand-in with the broker's network.create and network.connect, which are what the
runtime port asks. QEMU forwards the VM's SSH from the address on that network alone. An SSH session of SECONDS (600) from the process's container into the guest, while others try the same address.

    probe.py [SECONDS]"""
import json
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "kvm-host"
sys.path.insert(0, str(HERE))
from host import IMAGE, SLOW, STATE, UID, Run, broker, clock, docker, done, environment, image, kvm_gid, note, say, sh, there, until, verdict  # noqa: E402

SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 600
NET, VM, PORT = "lab-reached", "lab-vm-58", 2222
# Waits for the network that is put on it after its start, then listens on that address alone; QEMU's control socket is none of TCP.
BOOT = f'''
import ipaddress, os, re, sys, time
subnet = sys.argv[1]
while True:
    found = [a for a in re.findall(r"\\|-- (\\S+)\\n\\s+/32 host LOCAL", open("/proc/net/fib_trie").read()) if ipaddress.ip_address(a) in ipaddress.ip_network(subnet)]
    if found: break
    time.sleep(0.2)
print("address", found[0], flush=True)
os.execvp("qemu-system-x86_64", ["qemu-system-x86_64", "-accel", "kvm", "-cpu", "host", "-m", "256", "-nodefaults", "-display", "none", "-serial", "stdio", "-no-reboot", "-kernel", "/guest/vmlinuz", "-initrd", "/guest/initrd",
    "-append", "console=ttyS0 quiet panic=-1 lab.ssh lab.key=" + sys.argv[2], "-netdev", f"user,id=n,hostfwd=tcp:{{found[0]}}:{PORT}-:22", "-device", "virtio-net-pci,netdev=n"])
'''
TRY = "import socket, sys\ntry:\n    s = socket.create_connection((sys.argv[1], int(sys.argv[2])), 5); print('CONNECTED', s.recv(20))\nexcept OSError as e:\n    print('no:', type(e).__name__, e)"


def tries(container, at, port=PORT):
    return docker("exec", container, "python3", "-I", "-c", TRY, at, str(port))[1]


def address(container, network):
    nets = json.loads(docker("inspect", "-f", "{{json .NetworkSettings.Networks}}", container)[1])
    return next((v["IPAddress"] for k, v in nets.items() if k.endswith(network)), None), {k: v["IPAddress"] for k, v in nets.items()}


environment()
a, b = Run(58), Run(59)
try:
    image(a)
    process = a.plugin.call("start_process", name="broker", command=["sleep", "86400"])
    others = b.plugin.call("start_process", name="broker", command=["sleep", "86400"])
    for r, name in ((a, "lab-agents-stand-in"), (b, "lab-other-runs")):
        r.register(name, ["sleep", "86400"], outbound=True, user=str(UID))
    note("networks", NET)
    broker("network.create", name=NET, outbound=False)
    docker_net = f"cs-{UID}-{NET}"  # as the broker names it for Docker
    its = json.loads(docker("network", "inspect", docker_net)[1])[0]
    subnet = its["IPAM"]["Config"][0]["Subnet"]
    say("the network:", {k: its[k] for k in ("Internal", "Options", "EnableIPv6")}, its["IPAM"]["Config"])
    sh("sh", "-c", f"rm -f {STATE}/lab58 {STATE}/lab58.pub; ssh-keygen -q -t ed25519 -N '' -f {STATE}/lab58")
    public = (STATE / "lab58.pub").read_text().split()[1]
    a.register(VM, ["python3", "-I", "-c", BOOT, subnet, public], features=["kvm"], user=f"{UID}:{kvm_gid(a)}", outbound=True)
    broker("network.connect", network=NET, id=docker("inspect", "-f", "{{.Id}}", process)[1])
    broker("network.connect", network=NET, id=docker("inspect", "-f", "{{.Id}}", VM)[1])
    at, all_ = address(VM, NET)
    say(f"the VM's container is at {all_}; the process's at {address(process, NET)[1]}")
    if not verdict(until(lambda: "GUEST-SSH" in docker("logs", VM)[1], 60 * SLOW, 0.5), "the guest is up in the registered container"):
        say(docker("logs", VM)[1][-600:])
    subprocess.run(["sudo", "docker", "exec", "-i", process, "sh", "-c", "umask 077; cat > /tmp/key"], input=(STATE / "lab58").read_bytes(), check=True)
    ssh = ["sudo", "docker", "exec", process, "ssh", "-i", "/tmp/key", "-p", str(PORT), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/tmp/known", "-o", "LogLevel=ERROR", f"root@{at}"]
    members = [docker("inspect", "-f", "{{.Name}}", i)[1] for i in json.loads(docker("network", "inspect", docker_net)[1])[0]["Containers"]]
    verdict(sorted(m.strip("/") for m in members) == sorted([process, VM]), f"its members: {members}")
    lines, began = [], clock()
    session = subprocess.Popen([*ssh, "uname -r; n=0; while :; do echo tick $n; n=$((n+1)); sleep 5; done"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    threading.Thread(target=lambda: [lines.append((clock() - began, x.strip())) for x in session.stdout], daemon=True).start()
    verdict(until(lambda: len(lines) > 1, 30 * SLOW), f"SSH from the process's container into the guest: {[x for _, x in lines[:2]]}")

    def others_try(when):
        yes = tries(process, at)
        verdict("CONNECTED" in yes, f"{when}: control, the process itself: {yes}")
        for who, said in (("the agent's container's stand-in", tries("lab-agents-stand-in", at)), ("a container of another run", tries("lab-other-runs", at)), ("another run's plugin's process", tries(others, at)),
                          ("the host, as the user", sh("python3", "-I", "-c", TRY, at, str(PORT))[1]), ("the host, as nobody", sh("sudo", "-u", "nobody", "python3", "-I", "-c", TRY, at, str(PORT))[1]),
                          ("the host, as root", sh("sudo", "python3", "-I", "-c", TRY, at, str(PORT))[1])):
            verdict("CONNECTED" not in said and "no:" in said, f"{when}: {who}: {said}")
        for net, addr in address(VM, NET)[1].items():
            if not net.endswith(NET):
                said = sh("python3", "-I", "-c", TRY, addr, str(PORT))[1]
                verdict("ConnectionRefused" in said, f"{when}: the VM container's outbound address, from the host, which reaches it: {said}")
    others_try("at the start")
    until(lambda: session.poll() is not None, SECONDS - (clock() - began), 1)
    lasted, gaps = clock() - began, [b_[0] - a_[0] for a_, b_ in zip(lines, lines[1:])]
    ticks = [int(x.split()[1]) for _, x in lines if x.startswith("tick")]
    verdict(session.poll() is None and lasted >= SECONDS and ticks == list(range(len(ticks))), f"the session is up after {lasted:.0f} s, {len(ticks)} lines in order, the longest pause between two {max(gaps):.1f} s")
    others_try("at the end")
    session.kill()
finally:
    a.forget()
    b.forget()
left = until(lambda: not there(VM), 30)
say("network.remove:", broker("network.remove", network=NET))
verdict(left, "nothing is left")
done()
