"""virtualization's host side: what the project needs to run containers and VMs, from
.plugins.virtualization: a Docker daemon of the sandbox's own, under Sysbox, and the host's
/dev/kvm. Build args, so install.sh builds in Docker Engine and QEMU only when asked for (the
Dockerfile's default is both), and values, so root-init.sh starts the daemon and opens the device
to the agent. VIRT-04: with Docker on, nothing inside the container limits the agent."""
KVM = "/dev/kvm"


def register(api):
    api.on_start(start)


def start(run):
    docker = run.env.get("VIRTUALIZATION_DOCKER") or "0"
    kvm = run.env.get("VIRTUALIZATION_KVM") or "0"
    run.pass_build_arg("VIRTUALIZATION_DOCKER", docker)
    run.pass_build_arg("VIRTUALIZATION_KVM", kvm)

    # Docker: run the sandbox under Sysbox, so the agent gets a Docker daemon of its own inside it.
    # Never the host's socket: with it the agent could reach every other sandbox and be root on the host.
    if docker == "1":
        if has(run, "nested_containers") is not True:
            run.die("Docker needs the Sysbox runtime (sysbox-runc) on this host, to give the sandbox a Docker "
                    "daemon of its own: install it (https://github.com/nestybox/sysbox), or switch "
                    ".plugins.virtualization.docker off in the project's settings")
        run.pass_value("VIRTUALIZATION_DOCKER", "1")
        run.pass_feature("sysbox")

    # KVM: hand the container the host's KVM device.
    if kvm == "1":
        group = has(run, "kvm")
        if isinstance(group, bool):
            run.die(f"{KVM} not found — virtualisation off in firmware, or kvm module not loaded "
                    "(switch .plugins.virtualization.kvm off in the project's settings)")
        run.pass_value("VIRTUALIZATION_KVM", "1")
        run.pass_feature("kvm")
        # The device node keeps the host's numeric group, which usually doesn't exist in the container.
        # root-init.sh needs the number to let the agent user open it on hosts where it isn't 0666.
        run.pass_value("KVM_DEVICE_GID", str(group))


def has(run, what: str):
    """What the host's runtime answers of `what` (RTM-05): whether its Docker lists the Sysbox runtime (nested_containers); the ID of
    /dev/kvm's group, or False where the host has no such device (kvm). No answer is no such thing."""
    try:
        return run.runtime("runtime.info")[what]
    except Exception:  # noqa: BLE001 - whatever it was: the run says what it needs
        return False
