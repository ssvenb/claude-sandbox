#!/bin/sh
# ASM-23: does systemd boot as PID 1 in a container, and under which privileges?
# -t: systemd writes its boot log to /dev/console, which Docker gives only with a tty.
# Each variant starts the image, waits up to 30 s, then reports: is the container still running,
# its exit code, `systemctl is-system-running` inside, and the tail of its log.
cd "$(dirname "$0")"
mkdir -p results
exec > results/run.log 2>&1
set -x
docker version --format 'docker {{.Server.Version}}'; uname -r
docker build -q -t lab023-systemd . || exit 1
set +x
TMPFS="--tmpfs /run --tmpfs /run/lock --tmpfs /tmp"
UNCONF="--security-opt seccomp=unconfined --security-opt apparmor=unconfined"
variant() {  # name, docker run flags...
  name=$1; shift
  docker rm -f lab023-$name >/dev/null 2>&1
  echo "=== $name: docker run $*"
  docker run -d -t --name lab023-$name "$@" lab023-systemd >/dev/null || { echo "    run failed"; return; }
  state=""
  for i in $(seq 1 30); do
    sleep 1
    [ "$(docker inspect -f '{{.State.Running}}' lab023-$name)" = true ] || break
    state=$(docker exec lab023-$name systemctl is-system-running 2>&1)
    case $state in running|degraded) break;; esac
  done
  echo "    running=$(docker inspect -f '{{.State.Running}} exit={{.State.ExitCode}}' lab023-$name)"
  echo "    is-system-running: ${state:-(no exec: container not running)}"
  if [ "$state" = degraded ]; then
    echo "    failed units:"; docker exec lab023-$name systemctl --failed --no-legend --plain 2>&1 | sed 's/^/      /'
  fi
  case $state in running|degraded)
    # what option A also needs: a user manager (user@UID, lingering) and `systemd-run --user --scope`
    um=$(docker exec lab023-$name sh -c 'useradd -m -u 999 name 2>/dev/null; loginctl enable-linger name; sleep 4; systemctl is-active user@999.service; su name -c "XDG_RUNTIME_DIR=/run/user/999 systemd-run --user --scope true >/dev/null 2>&1 && echo scope-ok || echo scope-failed"; findmnt -n -o FSTYPE /run/user/999 || echo "plain dir (no tmpfs)"' 2>&1 | tr '\n' ' ')
    echo "    user manager: $um";;
  esac
  echo "    log (last lines):"; docker logs lab023-$name 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | tail -6 | sed 's/^/      /'
  docker rm -f lab023-$name >/dev/null 2>&1
}
# (1) option A′'s flags: the user's uid, no capabilities
variant 1-uid-capdrop --user 999:1000 --cap-drop ALL --security-opt no-new-privileges
# (2) root, Docker's default capabilities (no CAP_SYS_ADMIN); cgroup mounted read-only by Docker
variant 2-root-default
# (3) root, default caps, tmpfs /run /tmp (what systemd would mount itself)
variant 3-root-tmpfs $TMPFS
# (4) root + CAP_SYS_ADMIN, private cgroup namespace: Docker still mounts /sys/fs/cgroup read-only
variant 4-root-sysadmin-rocgroup --cap-add SYS_ADMIN --cgroupns private $TMPFS
# (5) as (4), seccomp and AppArmor off too, cgroup still read-only
variant 5-root-sysadmin-unconfined-rocgroup --cap-add SYS_ADMIN --cgroupns private $TMPFS $UNCONF
# (6) root, writable cgroup (the host's cgroup tree bind-mounted rw), but no CAP_SYS_ADMIN
variant 6-root-rwcgroup-nosysadmin --cgroupns host -v /sys/fs/cgroup:/sys/fs/cgroup:rw $TMPFS $UNCONF
# (7) root + CAP_SYS_ADMIN + writable cgroup, default seccomp/AppArmor
variant 7-root-sysadmin-rwcgroup --cap-add SYS_ADMIN --cgroupns host -v /sys/fs/cgroup:/sys/fs/cgroup:rw $TMPFS
# (8) as (7), seccomp and AppArmor off
variant 8-root-sysadmin-rwcgroup-unconfined --cap-add SYS_ADMIN --cgroupns host -v /sys/fs/cgroup:/sys/fs/cgroup:rw $TMPFS $UNCONF
# (9) the user's uid with CAP_SYS_ADMIN and a writable cgroup: root is what is missing
variant 9-uid-sysadmin-rwcgroup --user 999:1000 --cap-add SYS_ADMIN --cgroupns host -v /sys/fs/cgroup:/sys/fs/cgroup:rw $TMPFS $UNCONF
# (10) root with no capability at all, writable cgroup
variant 10-root-capdrop-rwcgroup --cap-drop ALL --cgroupns host -v /sys/fs/cgroup:/sys/fs/cgroup:rw $TMPFS
# (11) --privileged (every capability, cgroup writable, no seccomp/AppArmor)
variant 11-privileged --privileged --cgroupns private $TMPFS
