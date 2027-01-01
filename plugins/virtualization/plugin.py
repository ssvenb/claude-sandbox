"""virtualization's host side: what the project needs to run containers and VMs, from
.plugins.virtualization: a Docker daemon of the sandbox's own, under Sysbox, and one VM at a time on the host's KVM.

Build args, so install.sh builds in Docker Engine and what `kvm` and `ssh kvm` need only when asked for (the
Dockerfile's default is both), and values, so root-init.sh starts the daemon and agent-init.sh says what VM there may be.
VIRT-04: with Docker on, nothing inside the container limits the agent.

With `kvm` on the agent's container gets no /dev/kvm (VIRT-05). The image of the VM's container is built where it is not there (vm.Dockerfile, VIRT-17); a container as the VM's will be
tries the device (VIRT-13, VIRT-14); and the run's KVM broker (host/broker.py) is started, which starts each VM (VIRT-12)."""
import hashlib
import importlib.util
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from common.host import failed_command, say, warn

HERE = Path(__file__).resolve().parent
KVM = "/dev/kvm"
IMAGE = "claude-sandbox-kvm"  # the VM's container's
PORT = 7023  # where the broker serves the agent, in its own container; bin/kvm knows it too
READY = 30  # seconds the broker has to answer there once it was started (VIRT-15)
TRIED = 60  # seconds the container that tries the device has
ASKED = 20  # seconds the URL of an image has to answer, once its build has failed
LOOK = 0.2  # seconds between two looks at a container, as somebody waits for it
WATCH = 2.0  # and as nobody does
OUTLIVES = 60  # seconds the VM's container may outlive a broker that was killed: more than it does (VIRT-38)
LINES = 20  # of what a program printed that an error message holds
# The plugin's own image: Debian 13's cloud image (VIRT-16).
DEBIAN = ("https://cloud.debian.org/images/cloud/trixie/20261217-2695/debian-13-genericcloud-amd64-20261217-2695.qcow2", "439392024a2d372cd83d32f115196f3eec70436ae98a5d3adbf3f9232b1b4369")
DEBIAN_GB = 3  # its virtual size
URL = re.compile(r"https?://[^\s\"'\\$`]+")
SHA256 = re.compile(r"[0-9a-fA-F]{64}")
# Of the plugin's own image the kernel and the initrd, for QEMU to start them itself (VIRT-34), and the package rsync, which it has not and `rsync -e ssh` needs (VIRT-31); any other is looked at before it is anybody's (SEC-153).
KERNEL = r"""FROM base AS look
RUN apt-get update && apt-get install -y --no-install-recommends e2fsprogs fdisk
RUN --mount=type=bind,from=image,source=/image.qcow2,target=/image.qcow2 set -e; qemu-img convert -O raw /image.qcow2 /raw; \
    at=$(( $(sfdisk --dump /raw | sed -n 's/^\/raw1 *: *start= *\([0-9]*\),.*/\1/p') * 512 )); \
    k=$(debugfs -R 'ls -p /boot' "/raw?offset=$at" 2>/dev/null | grep -oE 'vmlinuz-[^/]+' | head -n 1); mkdir /own; \
    debugfs -R "dump /boot/$k /own/vmlinuz" "/raw?offset=$at"; debugfs -R "dump /boot/initrd.img-${k#vmlinuz-} /own/initrd" "/raw?offset=$at"; \
    rm /raw; test -s /own/vmlinuz; test -s /own/initrd; \
    apt-get download rsync; mv rsync_*.deb /own/rsync.deb; chmod 444 /own/*"""
LOOKED_AT = r"""FROM base AS look
RUN --mount=type=bind,from=image,source=/image.qcow2,target=/image.qcow2 python3 -I /opt/kvm/vm.py check /image.qcow2 @DISK@ && mkdir /own"""


def register(api):
    api.on_start(start)


def start(run):
    docker = run.env.get("VIRTUALIZATION_DOCKER") or "0"
    kvm = run.env.get("VIRTUALIZATION_KVM") or "0"
    run.pass_build_arg("WITH_DOCKER", docker)
    run.pass_build_arg("WITH_KVM", kvm)

    # Docker: run the sandbox under Sysbox, so the agent gets a Docker daemon of its own inside it.
    # Never the host's socket: with it the agent could reach every other sandbox and be root on the host.
    if docker == "1":
        if has(run, "nested_containers") is not True:
            run.die("Docker needs the Sysbox runtime (sysbox-runc) on this host, to give the sandbox a Docker "
                    "daemon of its own: install it (https://github.com/nestybox/sysbox), or switch "
                    ".plugins.virtualization.docker off in the project's settings")
        run.pass_value("VIRTUALIZATION_DOCKER", "1")
        run.pass_feature("sysbox")

    if kvm == "1":
        group = has(run, "kvm")
        if isinstance(group, bool):
            run.die(f"{KVM} not found — virtualisation off in firmware, or kvm module not loaded "
                    "(switch .plugins.virtualization.kvm off in the project's settings)")
        virtual_machines(run, group)


def has(run, what: str):
    """What the host's runtime answers of `what` (RTM-05): whether its Docker lists the Sysbox runtime (nested_containers); the ID of
    /dev/kvm's group, or False where the host has no such device (kvm). No answer is no such thing."""
    try:
        return run.runtime("runtime.info")[what]
    except Exception:  # noqa: BLE001 - whatever it was: the run says what it needs
        return False


# --- the VMs --------------------------------------------------------------------------------------------------------------

def virtual_machines(run, group: int) -> None:
    its = settings(run)
    image = built(run, its)
    tried(run, image, group)
    broker(run, its, image, group)
    run.pass_value("VIRTUALIZATION_KVM", "1")
    for name, value in (("CPUS", "cpus"), ("MEMORY_GB", "memory_gb"), ("DISK_GB", "disk_gb"), ("IMAGE_GB", "image_gb"), ("IDLE_MINUTES", "idle_minutes"), ("HOST_VMS", "host_vms")):
        run.pass_value(f"VIRTUALIZATION_{name}", str(its[value]))
    say(f"🖥️  virtualization: one VM on demand (`kvm up`): {its['cpus']} CPUs, {its['memory_gb']} GiB of memory, a disk of {its['disk_gb']} GiB")


def settings(run) -> dict:
    """VIRT-16, as they are as the run starts."""
    found = {name: int(run.env.get(f"VIRTUALIZATION_{name.upper()}") or default)
             for name, default in (("host_vms", 2), ("cpus", 2), ("memory_gb", 4), ("disk_gb", 20), ("image_gb", 10))}
    idle = run.env.get("VIRTUALIZATION_IDLE_MINUTES")
    found["idle_minutes"] = 5 if idle in (None, "") else int(idle)
    url, sha256 = run.env.get("VIRTUALIZATION_IMAGE") or "", run.env.get("VIRTUALIZATION_IMAGE_SHA256") or ""
    if url and not URL.fullmatch(url):
        run.die(".plugins.virtualization.image is no http or https URL of an image (without spaces, quotes, `\\` and `$`)")
    if url and not SHA256.fullmatch(sha256):
        run.die(".plugins.virtualization.image needs .plugins.virtualization.imageSha256, the SHA-256 of the image in 64 hexadecimal digits: "
                f"{'there is none' if not sha256 else 'it is none'}")
    if not url and found["disk_gb"] < DEBIAN_GB:
        run.die(f".plugins.virtualization.diskGb: the plugin's own Debian 13 image needs {DEBIAN_GB} GiB or more")
    return {**found, "own": not url, "url": url or DEBIAN[0], "sha256": sha256.lower() if url else DEBIAN[1]}


def recipe(its: dict) -> str:
    """vm.Dockerfile, filled in."""
    filled = {"@PROGRAM@": (HERE / "host/vm.py").read_text().rstrip("\n"), "@SHA256@": its["sha256"], "@URL@": its["url"], "@LOOK@": KERNEL if its["own"] else LOOKED_AT.replace("@DISK@", str(its["disk_gb"]))}
    return re.sub("|".join(filled), lambda m: filled[m[0]], (HERE / "vm.Dockerfile").read_text())


def built(run, its: dict) -> str:
    """The name of the image of the VM's container, which says what it was built from: built where there is none (VIRT-17, VIRT-18)."""
    text = recipe(its)
    image = f"{IMAGE}:{hashlib.sha256(text.encode()).hexdigest()[:16]}"
    try:
        if any(image in found["names"] for found in run.runtime("image.list", {"name": image})):
            return image
        say(f"🔨 virtualization: building the image {image} of its VMs (some minutes, once)")
        done = run.runtime("image.build", {"name": image, "recipe": text})
    except Exception as e:  # noqa: BLE001 - the service's refusal, or that it is away
        run.die(f"the image {image} of its VMs could not be built: {said_by(e)}")
    if done["exit"]:
        run.die(f"the image {image} of its VMs, with {'its own Debian 13 image' if its['own'] else 'the image of .plugins.virtualization.image'}, could not be built:\n{last(done['output'])}{unfetched(its['url']) if 'digest mismatch' in done['output'] else ''}")
    return image


def unfetched(url: str) -> str:
    """Why nobody gets the image from there, "" where it is there: Docker takes the page of an error for the image, and says only that it has another SHA-256."""
    try:
        urllib.request.urlopen(url, timeout=ASKED).close()
    except urllib.error.HTTPError as e:
        return f"\nThe image was not there to be fetched: {url} answers {e.code} {e.reason}"
    except (OSError, ValueError):  # what became of it since says nothing of the build
        pass
    return ""


def tried(run, image: str, group: int) -> None:
    """VIRT-13, VIRT-14: in a container that is started as the VM's will be, which goes again."""
    def no(why: str) -> None:
        run.die(f"a container of yours cannot open {KVM}, which belongs to the group {group}: {why} (switch .plugins.virtualization.kvm off in the project's settings)")
    try:
        name = run.register_container(workload(run, image, group, "probe"))
        until = time.monotonic() + TRIED
        while (found := run.runtime("workload.inspect", {"name": name}))["state"] != "ended" and time.monotonic() < until:
            time.sleep(LOOK)
        said = run.runtime("workload.log", {"name": name})
        run.runtime("workload.remove", {"name": name})
    except Exception as e:  # noqa: BLE001 - Docker could not start it, say
        no(said_by(e))
    answer = re.search(r'^\{"kvm": (null|".*"), "forwards": "(.*)"\}\s*$', said, re.M)
    if found["exit"] != 0 or not answer:
        no(f"it did not say (exit status {found['exit']}): {last(said)}")
    if answer[1] != "null":
        no(answer[1].strip('"'))
    if answer[2] != "0":
        run.die("the container of a VM would forward packets between its networks: root's Docker broker is of an earlier version. Run `sudo ./install-host.sh`, then ./install.sh")


def host_module():
    """host/broker.py, for what both say of the VM's container."""
    spec = importlib.util.spec_from_file_location("virtualization_broker", HERE / "host/broker.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def workload(run, image: str, group: int, what: str) -> dict:
    return host_module().workload(run.env["RUN_ID"], image, group, run.plugin_volume("vm"), what)


def broker(run, its: dict, image: str, group: int) -> None:
    """The run's KVM broker, until it answers; watched from then on."""
    args = ["--port", str(PORT), "--run-id", run.env["RUN_ID"], "--image", image, "--group", str(group), *(["--own"] if its["own"] else [])]
    for name in ("host_vms", "cpus", "memory_gb", "disk_gb", "image_gb", "idle_minutes"):
        args += [f"--{name.replace('_', '-')}", str(its[name])]
    module = host_module()
    name = run.start_process(module.PROCESS, ["host/broker.py", *args], serves=PORT)
    until = time.monotonic() + READY
    while not answers(name):
        if (status := ended(run, name)) is not None:
            run.die(f"the KVM broker exited during its start (status {status}); the last it said:\n{printed(run, name)}")
        if time.monotonic() > until:
            run.die(f"the KVM broker did not answer on its port {PORT} within {READY} s; the last it said:\n{printed(run, name)}")
        time.sleep(LOOK)
    over = threading.Event()
    run.on_exit(over.set)
    threading.Thread(target=watch, args=(run, name, module.name_of(run.env["RUN_ID"]), module.VMS + run.env["RUN_ID"], over), daemon=True, name="kvm broker").start()


def answers(name: str) -> bool:
    """A connection that brings no secret is ended by the broker itself."""
    try:
        with socket.create_connection((name, PORT), 2) as s:
            s.settimeout(5)
            s.sendall(b"{}\n")
            return s.recv(1) == b""
    except ConnectionResetError:
        return True
    except OSError:
        return False


def watch(run, name: str, vm: str, claim: str, over: threading.Event) -> None:
    """VIRT-38: a broker that has ended while its run is open: its user is warned, and its VM counts no more once the VM's container is gone, which ends by itself."""
    while (status := ended(run, name)) is None:
        if over.wait(WATCH):
            return
    if over.is_set() or status == GONE:  # the session's end
        return
    warn("virtualization", failed_command(["the KVM broker"], status, printed(run, name)) + "\nThere is no `kvm` for this session any more: a new or a resumed one starts another broker")
    until = time.monotonic() + OUTLIVES
    while ended(run, vm) is None and time.monotonic() < until:
        if over.wait(WATCH):
            return
    try:
        run.data.remove("plugin", claim)
    except Exception as e:  # noqa: BLE001 - it counts no more once the run is closed
        warn("virtualization", f"the run's VM counts against hostVms until the run ends: {said_by(e)}")


GONE = "gone"


def ended(run, name: str) -> int | str | None:
    """The exit status of the container, GONE where it is there no more, or the run is not; None while it runs, or nobody can say."""
    try:
        found = run.runtime("workload.inspect", {"name": name})
    except Exception as e:  # noqa: BLE001 - the service away, or the runtime: it is asked again
        return GONE if getattr(e, "kind", None) in ("not_found", "refused") else None
    return found["exit"] if found["state"] == "ended" else None


def printed(run, name: str) -> str:
    try:
        return run.runtime("workload.log", {"name": name, "tail": LINES}).rstrip("\n")
    except Exception as e:  # noqa: BLE001
        return f"(it cannot be read: {said_by(e)})"


def last(text: str) -> str:
    return "\n".join(text.rstrip().splitlines()[-LINES:])


def said_by(e: Exception) -> str:
    return getattr(e, "message", None) or str(e) or type(e).__name__
