# Sourced by run.sh, with N (the lab number, e.g. 002) and REPO set. The real broker, run as root in
# this machine's own namespaces, set up as install-host.sh sets it up: its code copied to a root-owned
# directory and run as `python3 -I broker.py --user NAME`, its socket only NAME may open (0600, owned
# by NAME, in a 0755 directory), its stage directory root's alone. Here "root" is reached through a
# privileged container that enters PID 1's namespaces (nsenter): the user is in this sandbox's docker
# group, which is root on it -- the very reason the real user is kept out of that group (SEC-17).
IMG=python@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
SOCKDIR=/run/claude-sandbox-lab$N
SOCK=$SOCKDIR/broker.sock
STAGE=/run/claude-sandbox-broker-lab$N
BDIR=/usr/local/lib/claude-sandbox-lab$N

as_root() {  # a shell command as root in this machine's namespaces (mount, uts, net, ipc, pid)
  docker run --rm --privileged --pid host "$IMG" nsenter -t 1 -m -u -n -i -p sh -c "$1"
}

start_broker() {  # [extra broker flags]
  docker rm -f "lab$N-broker" >/dev/null 2>&1
  as_root "rm -rf $BDIR $SOCKDIR $STAGE && mkdir -p -m 755 $BDIR $SOCKDIR \
    && cp $REPO/src/broker/broker.py $REPO/src/broker/sandbox_api.py $BDIR/ && chown -R root:root $BDIR \
    && chmod 644 $BDIR/*.py"
  docker run -d --name "lab$N-broker" --privileged --pid host "$IMG" nsenter -t 1 -m -u -n -i -p \
    python3 -I "$BDIR/broker.py" --user "$(id -un)" --socket "$SOCK" --stage-dir "$STAGE" "$@" >/dev/null
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -S "$SOCK" ] && break; sleep 0.5; done
  echo "broker (as root, real binding unless --no-bind): $(ps -eo user,args | grep "[b]roker.py --user" | head -1)"
  echo "its socket: $(ls -l "$SOCK" | awk '{print $1, $3, $4}') $SOCK; its directory: $(ls -ld "$SOCKDIR" | awk '{print $1, $3}')"
}

stop_broker() {
  docker rm -f "lab$N-broker" >/dev/null 2>&1
  # A container created but never started keeps its staged bind (the next broker's prepare() would
  # release it): unmounted here, so that the stage directory goes too.
  as_root "for m in $STAGE/*/*; do mountpoint -q \$m && umount \$m; done 2>/dev/null; rm -rf $SOCKDIR $STAGE $BDIR"
}
