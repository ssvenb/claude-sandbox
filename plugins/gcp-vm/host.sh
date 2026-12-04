# shellcheck shell=bash
# Host stage. Starts this run's VM broker (host/broker.py) on YOUR machine and hands the container
# nothing but its socket: the identity that creates VMs stays in the broker, so the agent gets one
# VM, through `vm up`, and no way to make another or past the quota.
#
# GCP_VM_SERVICE_ACCOUNT, GCP_VM_AUTH_PROJECT and GCP_VM_CREDENTIAL_FILE are filled from the
# gcp-service-account authentication GCP_VM_AUTH names; GCP_VM_SERVICE_ACCOUNT_VM, the VM's own, from
# the one GCP_VM_VM_AUTH (vmAuth) names, if any.

[[ ${GCP_VM_SERVICE_ACCOUNT:-} =~ ^[^@[:space:]]+@[^@[:space:]]+\.gserviceaccount\.com$ ]] \
  || die "gcp-vm: authentication '${GCP_VM_AUTH:-}' must be a gcp-service-account with a serviceAccount (…@….iam.gserviceaccount.com)."
[[ ${GCP_VM_REGION:-} =~ ^[a-z]+-[a-z]+[0-9]+$ ]] \
  || die "gcp-vm: '${GCP_VM_REGION:-}' is not a region (europe-west4, say): set .plugins[\"gcp-vm\"].region in the project group's settings (it replaces zone: the VM goes in the first of the region's zones with room)."
GCP_VM_PROJECT=${GCP_VM_PROJECT:-${GCP_VM_AUTH_PROJECT:-}}
if [ -z "$GCP_VM_PROJECT" ] && [[ $GCP_VM_SERVICE_ACCOUNT =~ @([a-z0-9-]+)\.iam\.gserviceaccount\.com$ ]]; then
  GCP_VM_PROJECT=${BASH_REMATCH[1]}
fi
[ -n "$GCP_VM_PROJECT" ] || die "gcp-vm: cannot tell the project from '$GCP_VM_SERVICE_ACCOUNT'; set .plugins[\"gcp-vm\"].project."
[ -z "${GCP_VM_CREDENTIAL_FILE:-}" ] || [ -r "$GCP_VM_CREDENTIAL_FILE" ] \
  || die "gcp-vm: the credentialFile of authentication '$GCP_VM_AUTH' is not readable: upload it in the sandbox settings again."
[ -z "${GCP_VM_VM_AUTH:-}" ] || [[ ${GCP_VM_SERVICE_ACCOUNT_VM:-} =~ ^[^@[:space:]]+@[^@[:space:]]+\.gserviceaccount\.com$ ]] \
  || die "gcp-vm: authentication '$GCP_VM_VM_AUTH' (.plugins[\"gcp-vm\"].vmAuth, the VM's) must be a gcp-service-account with a serviceAccount (…@….iam.gserviceaccount.com)."
command -v ssh >/dev/null || die "gcp-vm: the broker needs ssh (openssh-client) on this machine."

# One directory per run, in one of yours that no one else can enter: it holds the SSH keys.
GCP_VM_ROOT="${TMPDIR:-/tmp}/gcp-vm-$(id -u)"
mkdir -p -m 700 "$GCP_VM_ROOT"
[ -O "$GCP_VM_ROOT" ] && [ ! -L "$GCP_VM_ROOT" ] || die "gcp-vm: '$GCP_VM_ROOT' is not yours; remove it and run again."
chmod 700 "$GCP_VM_ROOT"
GCP_VM_DIR=$GCP_VM_ROOT/$RUN_ID
mkdir -p -m 700 "$GCP_VM_DIR/sandbox"
GCP_VM_PID_FILE=$GCP_VM_DIR/broker.pid
GCP_VM_LOG=$GCP_VM_DIR/broker.log
GCP_VM_SOCK=$GCP_VM_DIR/sandbox/vm.sock
# Where the broker shows the run's VM to the web UI while it exists (web.sh), one file for every run.
GCP_VM_ITEMS=$HOME/.local/state/claude-sandbox/gcp-vm/items.json
mkdir -p "${GCP_VM_ITEMS%/*}"

# A broker of this run still going (its run.sh killed, the run resumed): it ends, and its VM with it.
if _pid=$(cat "$GCP_VM_PID_FILE" 2>/dev/null) && kill -0 "$_pid" 2>/dev/null; then
  kill "$_pid" 2>/dev/null || true
  for _ in $(seq 1 100); do kill -0 "$_pid" 2>/dev/null || break; sleep 0.1; done
fi
unset _pid
rm -f "$GCP_VM_SOCK"

GCP_VM_ARGS=(--state-dir "$GCP_VM_DIR" --run-id "$RUN_ID" --project "$GCP_VM_PROJECT" --region "$GCP_VM_REGION"
             --service-account "$GCP_VM_SERVICE_ACCOUNT" --owner-pid "$$"
             --items-file "$GCP_VM_ITEMS")
[ -z "${GCP_VM_CREDENTIAL_FILE:-}" ] || GCP_VM_ARGS+=(--credential-file "$GCP_VM_CREDENTIAL_FILE")
[ -z "${GCP_VM_MACHINE_TYPE:-}" ] || GCP_VM_ARGS+=(--machine-type "$GCP_VM_MACHINE_TYPE")
[ -z "${GCP_VM_DISK_GB:-}" ] || GCP_VM_ARGS+=(--disk-gb "$GCP_VM_DISK_GB")
[ -z "${GCP_VM_IMAGE:-}" ] || GCP_VM_ARGS+=(--image "$GCP_VM_IMAGE")
[ -z "${GCP_VM_NETWORK:-}" ] || GCP_VM_ARGS+=(--network "$GCP_VM_NETWORK")
[ -z "${GCP_VM_SUBNETWORK:-}" ] || GCP_VM_ARGS+=(--subnetwork "$GCP_VM_SUBNETWORK")
[ -z "${GCP_VM_VM_AUTH:-}" ] || GCP_VM_ARGS+=(--vm-service-account "$GCP_VM_SERVICE_ACCOUNT_VM")

# Its log goes to a file: run.sh shares its terminal with the agent's TUI.
"$PLUGIN_DIR/host/broker.py" "${GCP_VM_ARGS[@]}" </dev/null >>"$GCP_VM_LOG" 2>&1 &
GCP_VM_PID=$!
echo "$GCP_VM_PID" >"$GCP_VM_PID_FILE"

# The exit hooks fire once the container is gone: the broker deletes the VM (it sends the delete and
# goes; Google finishes it), and the run's directory, keys and all, goes with it.
gcp_vm_stop() {
  kill "$GCP_VM_PID" 2>/dev/null || true
  for _ in $(seq 1 300); do kill -0 "$GCP_VM_PID" 2>/dev/null || break; sleep 0.1; done
  rm -rf "$GCP_VM_DIR"
}
on_exit gcp_vm_stop

for _ in $(seq 1 300); do
  [ -S "$GCP_VM_SOCK" ] && break
  kill -0 "$GCP_VM_PID" 2>/dev/null || die "gcp-vm: the broker exited during startup."$'\n'"$(cat "$GCP_VM_LOG")"
  sleep 0.1
done
[ -S "$GCP_VM_SOCK" ] || die "gcp-vm: the broker's socket did not appear."$'\n'"$(cat "$GCP_VM_LOG")"

# Read-only: connecting to a socket needs no write.
pass_mount "$GCP_VM_DIR/sandbox" /run/gcp-vm ro
pass_value GCP_VM_MACHINE_TYPE "${GCP_VM_MACHINE_TYPE:-n2-standard-4}"
[ -z "${GCP_VM_BRIEFING:-}" ] || pass_value GCP_VM_BRIEFING "$GCP_VM_BRIEFING"
echo "☁️  gcp-vm: one ${GCP_VM_MACHINE_TYPE:-n2-standard-4} VM on demand in $GCP_VM_PROJECT/$GCP_VM_REGION (log: $GCP_VM_LOG)"
