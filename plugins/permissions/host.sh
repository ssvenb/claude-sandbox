# shellcheck shell=bash
# Host stage: the tools the agent may sudo, from .plugins.permissions.tools. A build arg, so
# install.sh builds in the ones the image lacks, and a value, so root-init.sh writes their sudoers.
# Settings stay on the host unless passed: the switches too, for root-init.sh and agent-init.sh.
pass_env PERMISSIONS_SUDO PERMISSIONS_HOME_INSTALLS

_perm_tools=$(plugin_config_json '.tools' '[]')
printf '%s' "$_perm_tools" | jq -e 'type == "array" and all(IN("apt", "npm", "pip", "chown", "mount", "network", "tcpdump", "strace"))' >/dev/null 2>&1 \
  || die "permissions: .plugins.permissions.tools in '$PROJECT_CONFIG_FILE' must list only: apt npm pip chown mount network tcpdump strace."
_perm_tools=$(printf '%s' "$_perm_tools" | jq -r 'unique | join(" ")')
if [ -n "$_perm_tools" ]; then
  pass_build_arg PERMISSIONS_TOOLS "$_perm_tools"
  pass_value PERMISSIONS_TOOLS "$_perm_tools"
fi
unset _perm_tools

# Docker Engine and QEMU are built in only when asked for (the Dockerfile's default is both).
pass_build_arg PERMISSIONS_DOCKER "${PERMISSIONS_DOCKER:-0}"
pass_build_arg PERMISSIONS_KVM "${PERMISSIONS_KVM:-0}"

# Docker: run the sandbox under Sysbox, so the agent gets a Docker daemon of its own inside it.
# Never the host's socket: with it the agent could reach every other sandbox and be root on the host.
if [ "${PERMISSIONS_DOCKER:-0}" = 1 ]; then
  docker info --format '{{range $name, $_ := .Runtimes}}{{$name}} {{end}}' 2>/dev/null | grep -qw sysbox-runc \
    || die "permissions: Docker needs the Sysbox runtime (sysbox-runc) on this host, to give the sandbox a Docker daemon of its own: install it (https://github.com/nestybox/sysbox), or switch .plugins.permissions.docker off in the project's settings"
  pass_value PERMISSIONS_DOCKER 1
  pass_arg --runtime=sysbox-runc
fi

# KVM: hand the container the host's KVM device.
if [ "${PERMISSIONS_KVM:-0}" = 1 ]; then
  [ -c /dev/kvm ] \
    || die "permissions: /dev/kvm not found — virtualisation off in firmware, or kvm module not loaded (switch .plugins.permissions.kvm off in the project's settings)"
  pass_value PERMISSIONS_KVM 1
  pass_arg --device /dev/kvm
  # The device node keeps the host's numeric group, which usually doesn't exist in the container.
  # root-init.sh needs the number to let the agent user open it on hosts where it isn't 0666.
  pass_value KVM_DEVICE_GID "$(stat -c '%g' /dev/kvm)"
fi
