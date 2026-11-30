# shellcheck shell=bash
# Host stage: what the project needs to run containers and VMs, from .plugins.virtualization: a
# Docker daemon of the sandbox's own, under Sysbox, and the host's /dev/kvm. Build args, so
# install.sh builds in Docker Engine and QEMU only when asked for (the Dockerfile's default is both),
# and values, so root-init.sh starts the daemon and opens the device to the agent.

pass_build_arg VIRTUALIZATION_DOCKER "${VIRTUALIZATION_DOCKER:-0}"
pass_build_arg VIRTUALIZATION_KVM "${VIRTUALIZATION_KVM:-0}"

# Docker: run the sandbox under Sysbox, so the agent gets a Docker daemon of its own inside it.
# Never the host's socket: with it the agent could reach every other sandbox and be root on the host.
if [ "${VIRTUALIZATION_DOCKER:-0}" = 1 ]; then
  sandbox_docker host.info 2>/dev/null | jq -e '.runtimes | index("sysbox-runc")' >/dev/null \
    || die "virtualization: Docker needs the Sysbox runtime (sysbox-runc) on this host, to give the sandbox a Docker daemon of its own: install it (https://github.com/nestybox/sysbox), or switch .plugins.virtualization.docker off in the project's settings"
  pass_value VIRTUALIZATION_DOCKER 1
  pass_feature sysbox
fi

# KVM: hand the container the host's KVM device.
if [ "${VIRTUALIZATION_KVM:-0}" = 1 ]; then
  [ -c /dev/kvm ] \
    || die "virtualization: /dev/kvm not found — virtualisation off in firmware, or kvm module not loaded (switch .plugins.virtualization.kvm off in the project's settings)"
  pass_value VIRTUALIZATION_KVM 1
  pass_feature kvm
  # The device node keeps the host's numeric group, which usually doesn't exist in the container.
  # root-init.sh needs the number to let the agent user open it on hosts where it isn't 0666.
  pass_value KVM_DEVICE_GID "$(stat -c '%g' /dev/kvm)"
fi
