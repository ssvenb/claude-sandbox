"""What 059, 061, 063 and 064 share: a Debian guest in a registered container (vm.py), the plugin's process with the relay (059's relay.py) and a stand-in for the agent's container, on two networks of the lab's as 058's."""
import json
import os
import subprocess
from pathlib import Path

from host import IMAGE, SLOW, STATE, UID, broker, clock, docker, image, kvm_gid, note, say, sh, there, until

LAB = Path(__file__).resolve().parents[1]
CHECK, VM = (LAB / "060-hostile-images/check.py").read_text(), (LAB / "kvm-host/vm.py").read_text()
RELAY, CLIENT = ((LAB / f"059-streamed-image/{n}.py").read_text() for n in ("relay", "vm-client"))
SECRET = "0123456789abcdef"
DIRECT = os.environ.get("LAB_DIRECT") == "1"  # vm.py, `direct`
CPUS = int(os.environ.get("LAB_CPUS", "2"))  # 1 on the emulated host: README.md, "The emulated host"


class Net:
    """An isolated network, made by the broker as the runtime port has it made; .add(container) → its address there."""

    def __init__(self, name):
        self.name = name
        note("networks", name)
        broker("network.create", name=name, outbound=False)
        self.docker = f"cs-{UID}-{name}"  # as the broker names it for Docker
        self.subnet = json.loads(docker("network", "inspect", self.docker)[1])[0]["IPAM"]["Config"][0]["Subnet"]

    def add(self, container):
        broker("network.connect", network=self.name, id=docker("inspect", "-f", "{{.Id}}", container)[1])
        return self.address(container)

    def address(self, container):
        return json.loads(docker("inspect", "-f", "{{json .NetworkSettings.Networks}}", container)[1])[self.docker]["IPAddress"]


def key(name):
    sh("sh", "-c", f"rm -f {STATE}/{name} {STATE}/{name}.pub; ssh-keygen -q -t ed25519 -N '' -C lab -f {STATE}/{name}")
    return (STATE / name).read_text(), (STATE / f"{name}.pub").read_text().strip()


class Guest:
    """VM number n of a run; its broker's process, its agent's stand-in; .ssh(command) from there, with strict host key checking against the key the broker made."""

    def __init__(self, run, n, image="base", memory=1024, cpus=CPUS, disk_gb=20, user_data=None, limit_as=None, arenas=None, cpu=None):
        self.run, self.n, self.name, self.agent = run, n, f"lab-debian-{n}", f"lab-agent-{n}"
        self.reached, self.agents = Net(f"lab-reached-{n}"), Net(f"lab-agents-{n}")
        private, public = key(f"labuser{n}")
        host, self.host_pub = key(f"labhost{n}")
        volume = run.plugin.call("plugin_volume", name=f"vm-{n}")
        spec = {"image": image, "subnet": self.reached.subnet, "user_key": public, "host_key": host, "host_pub": self.host_pub, "user_data": user_data, "memory": memory, "cpus": cpus, "disk_gb": disk_gb, "limit_as": limit_as, "arenas": arenas, "cpu": cpu, "serial": os.environ.get("LAB_SERIAL") != "none", "uefi": os.environ.get("LAB_UEFI") == "1", "direct": DIRECT}
        self.began = clock()
        run.register(self.name, ["python3", "-I", "-c", VM, json.dumps(spec), CHECK], features=["kvm"], user=f"{UID}:{kvm_gid(run)}", outbound=True,
                     mounts=[{"source": {"volume": volume}, "target": "/v", "readonly": False}])
        at = self.reached.add(self.name)
        self.process = run.plugin.call("start_process", name=f"broker-{n}", command=["python3", "-I", "-c", RELAY, SECRET, self.agents.subnet, at])
        self.reached.add(self.process)
        self.relay = self.agents.add(self.process)
        if not until(lambda: f"relay at {self.relay}" in docker("logs", self.process)[1], 30 * SLOW):
            raise RuntimeError(f"the relay is not at {self.relay}: {docker('logs', self.process)[1]}")
        run.register(self.agent, ["sleep", "86400"], outbound=True, user=str(UID))
        self.agents.add(self.agent)
        self.put("/tmp/client.py", CLIENT)
        self.put("/tmp/key", private)
        self.put("/tmp/known", f"vm {self.host_pub}\n")

    def put(self, path, text):
        subprocess.run(["sudo", "docker", "exec", "-i", self.agent, "sh", "-c", f"umask 077; cat > {path}"], input=text.encode(), check=True)

    def send(self, source, sha256="-"):
        return docker("exec", self.agent, "python3", "-I", "/tmp/client.py", self.relay, SECRET, "send", source, sha256)[1]

    def command(self, *command):
        return ["sudo", "docker", "exec", self.agent, "ssh", "-i", "/tmp/key", "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=/tmp/known", "-o", "HostKeyAlias=vm", "-o", "LogLevel=ERROR", "-o", f"ConnectTimeout={int(10 * SLOW)}",
                "-o", f"ProxyCommand=python3 -I /tmp/client.py {self.relay} {SECRET} proxy", "agent@vm", *command]

    def ssh(self, command, timeout=600):
        try:
            return sh(*self.command(command), timeout=timeout)
        except subprocess.TimeoutExpired:
            return 255, "timeout"

    def login(self, within):
        """Seconds from the container's start to the first SSH login; None where there was none within `within`."""
        def one():
            code, self.said = self.ssh("true", 60 * SLOW)
            if docker("inspect", "-f", "{{.State.Running}}", self.name)[1] != "true":
                raise RuntimeError(f"the VM's container has ended: {docker('logs', self.name)[1].splitlines()[-1]}")
            if "No user exists" in self.said or "verification failed" in self.said or "Permission denied" in self.said and clock() - self.began > 30 * SLOW:
                raise RuntimeError(f"no login will come: {self.said}")
            return code == 0
        return clock() - self.began if until(one, within - (clock() - self.began), 1) else None

    def events(self):
        return [json.loads(x) for x in docker("logs", self.name)[1].splitlines() if x.startswith("{")]

    def why(self):
        say(getattr(self, "said", ""), docker("logs", self.name)[1][-800:], docker("exec", self.name, "tail", "-c", "800", "/tmp/console")[1], docker("logs", self.process)[1][-300:])

    def gone(self):
        ok = until(lambda: not there(self.name) and not there(self.process), 30 * SLOW)
        for net in (self.reached, self.agents):
            broker("network.remove", network=net.name)
        return bool(ok)
