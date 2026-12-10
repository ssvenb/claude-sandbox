# shellcheck shell=bash
# Host stage: the project's server command, from its config —
#
#   { "plugins": { "dev-server": { "command": "pnpm dev --host 0.0.0.0 --port 3000", "port": 3000,
#                                  "demoSetup": ["./scripts/seed-demo-data"] } } }
#
# The command runs in the sandbox at every boot, for the agent's own checks (agent-init.sh); nothing
# there is published. With a port, and where the run's role has `demo` on (SANDBOX_DEMO, the core's:
# DEV-74), it runs a second time for you: once the run's container is up, a sibling one from the same
# image serves the agent's checkout (the run's mirror), runs demoSetup first, restarts the command on
# every change (bin/demo-server), and its port is published for the run's session: a button in its
# chat, a tag on its branch in the dashboard's running now. At most one running session of a branch
# has one: the core refuses another before it starts (the branch's demo lock, DEV-80). The manifest's
# `demo` names the settings the core needs on to give a run one. The agent's code runs in there, never on this machine. It gets
# what the sibling plugins hand the sandbox, and with .agentHome true the agent's home (the run's
# copy of your ~/.claude, when the sandbox has it too: settings and conversations, never your login),
# never the App key or the host's Docker socket.
# No command → the plugin does nothing, which is why it can stay on by default. A project whose .run is
# false (one an agent must only read the code of, never run) starts neither (DEV-93); one that sets it
# to anything else is refused (DEV-94).

# As JSON, so that a string "false" (or "true") is refused, not taken for the switch (DEV-94).
DEV_SERVER_RUN=$(plugin_config_json '.run' true)
case $DEV_SERVER_RUN in
  true|false) ;;
  *) die "dev-server: .plugins[\"dev-server\"].run must be true or false." ;;
esac
DEV_SERVER_COMMAND=$(plugin_config '.command' '')
[ -n "$DEV_SERVER_COMMAND" ] || return 0
if [ "$DEV_SERVER_RUN" = false ]; then
  echo "⏭️  dev-server: the project's server is not run (its .run is false)"
  return 0
fi
pass_value DEV_SERVER_COMMAND "$DEV_SERVER_COMMAND"
echo "🚀 dev-server: starting \`$DEV_SERVER_COMMAND\` at boot"

# No port → no demo container: the server runs in the sandbox alone. Nor without a demo for the run's
# role (DEV-75): a role whose `demo` is off or unset, or no role.
DEMO_SERVER_PORT=$(plugin_config '.port' '')
[ -n "$DEMO_SERVER_PORT" ] || return 0
[[ $DEMO_SERVER_PORT =~ ^[0-9]+$ ]] || die "dev-server: .plugins[\"dev-server\"].port must be a port number (got: '$DEMO_SERVER_PORT')."
if [ "${SANDBOX_DEMO:-0}" != 1 ]; then
  echo "⏭️  dev-server: no demo container (the role ${SANDBOX_ROLE:-<none>} has no demo)"
  return 0
fi
DEMO_SERVER_PORT=$((10#$DEMO_SERVER_PORT))
DEMO_SERVER_SETUP=$(plugin_config_json '.demoSetup' '[]')
printf '%s' "$DEMO_SERVER_SETUP" | jq -e 'type == "array" and all(type == "string")' >/dev/null 2>&1 \
  || die "dev-server: .plugins[\"dev-server\"].demoSetup must be an array of strings."

# What the sibling plugins hand the sandbox (plugin_siblings: a proxy's sockets, certificates,
# Sysbox and its Docker daemon): the demo container takes their SANDBOX_SPEC entries and runs their
# container stages (bin/demo-server). And, with .agentHome true, the agent's home (AGENT_HOME_SPEC:
# Claude's copy of your ~/.claude, without your login: DEV-66).
DEMO_SERVER_PLUGINS=$(plugin_siblings | xargs)
# shellcheck disable=SC2086  # one argument per plugin name
plugin_spec $DEMO_SERVER_PLUGINS
DEMO_SERVER_SPEC=(${PLUGIN_SPEC[@]+"${PLUGIN_SPEC[@]}"})
# As JSON, so that a string "true" (or "false") is refused, not taken for the switch (DEV-95).
case $(plugin_config_json '.agentHome' false) in
  true) DEMO_SERVER_SPEC+=(${AGENT_HOME_SPEC[@]+"${AGENT_HOME_SPEC[@]}"}) ;;
  false) ;;
  *) die "dev-server: .plugins[\"dev-server\"].agentHome must be true or false." ;;
esac

# The run's mirror of /workspace, which the demo container serves (the core's).
workspace_mirror
DEMO_SERVER_MIRROR=$WORKSPACE_MIRROR

# Where the web UI listens (drivers/web/main.py exports it for every run it starts), so the link
# works from wherever the page was opened: {host} is the name the page was opened by. Behind
# drivers/web/serve-oauth.sh's sign-in (SANDBOX_WEB_SUBDOMAINS) the port listens on loopback alone,
# anywhere else it would skip the sign-in, and the link is the web UI's subdomain
# <RUN_ID>-<port>.<its host>, which its server relays to the item's `upstream`.
DEMO_SERVER_BIND=${SANDBOX_WEB_BIND:-127.0.0.1}
[ -z "${SANDBOX_WEB_SUBDOMAINS:-}" ] || DEMO_SERVER_BIND=127.0.0.1
case $DEMO_SERVER_BIND in
  0.0.0.0|127.0.0.1) DEMO_SERVER_HOST='{host}' ;;
  *) DEMO_SERVER_HOST=${SANDBOX_WEB_NAME:-$DEMO_SERVER_BIND} ;;
esac
DEMO_SERVER_VIA_WEB=${SANDBOX_WEB_SUBDOMAINS:-}
DEMO_SERVER_STATE=$HOME/.local/state/claude-sandbox/dev-server
mkdir -p "$DEMO_SERVER_STATE"

# demo_server_items <jq filter>: the run's link for the web UI (web.sh: its chat's button, its branch's tag), one file for
# every run, rewritten under a lock.
demo_server_items() {
  (
    flock 9
    items=$({ cat "$DEMO_SERVER_STATE/items.json" 2>/dev/null || echo '[]'; } \
      | jq -c "map(select(.run_id != \"$RUN_ID\")) | $1")
    printf '%s\n' "$items" >"$DEMO_SERVER_STATE/items.json"
  ) 9>"$DEMO_SERVER_STATE/items.lock"
}

# The demo container, as the broker's sandbox.create takes it (layer 2's sandbox_docker.py, through the sandbox service's `sandbox_docker`).
# Its env holds what the plugins pass it (tokens): on stdin, never an argument (#84).
DEMO_SERVER_REQUEST=$({ [ ${#DEMO_SERVER_SPEC[@]} -eq 0 ] || printf '%s\0' "${DEMO_SERVER_SPEC[@]}"; } \
  | sandbox_docker spec - | jq \
  --arg name "sandbox-demo-$RUN_ID" --arg mirror "$DEMO_SERVER_MIRROR" --arg bind "$DEMO_SERVER_BIND" \
  --argjson port "$DEMO_SERVER_PORT" --arg plugins "$DEMO_SERVER_PLUGINS" --arg uid "$(id -u)" \
  --arg command "$DEV_SERVER_COMMAND" --arg setup "$DEMO_SERVER_SETUP" '
  . as $spec | $spec + {name: $name, remove: true, entrypoint: "/opt/plugins/dev-server/bin/demo-server",
    mounts: ($spec.mounts + [{source: $mirror, target: "/workspace"}]),
    ports: ($spec.ports + [{container: $port, host_ip: $bind}]),
    env: ($spec.env + {DEMO_SERVER_PLUGINS: $plugins, HOST_UID: $uid, DEMO_SERVER_COMMAND: $command,
                       DEMO_SERVER_SETUP: $setup})}')

# demo_server_leftovers: removes every demo container whose run has no running session left (DEV-92):
# whose run's own container (sandbox-<RUN_ID>) is not running. A demo container starts only once its
# run's runs (not once it is created: a sweep between the two would take a fresh demo), and goes with
# it (the exit hook below); one left behind lost its run to a crash or a reboot, and this run's own,
# one a resumed run left, would keep its new one from starting. "Its run's container is not running"
# stands for "its run has no running session", which only the session daemon knows and no plugin asks.
demo_server_leftovers() {
  local listed running id
  listed=$(sandbox_docker sandbox.list '{}') || return 0
  running=$(jq -r '.[] | select(.running) | .name' <<<"$listed")
  for id in $(jq -r '.[].name | select(test("^sandbox-demo-[0-9a-f]{6}$")) | ltrimstr("sandbox-demo-")' <<<"$listed"); do
    grep -qx "sandbox-$id" <<<"$running" && continue
    sandbox_docker sandbox.remove "{\"id\": \"sandbox-demo-$id\", \"force\": true}" >/dev/null 2>&1 \
      && echo "🧹 dev-server: removed sandbox-demo-$id, which its run left behind"
  done
}

# In the background: the image is built and the container started only after the host stages.
(
  name=sandbox-demo-$RUN_ID
  demo_server_leftovers
  until image=$(sandbox_docker sandbox.inspect "{\"id\": \"sandbox-$RUN_ID\"}" 2>/dev/null | jq -er 'select(.running) | .image'); do
    sleep 2
  done
  jq --arg image "$image" '. + {image: $image, detach: true}' <<<"$DEMO_SERVER_REQUEST" | sandbox_docker run - >/dev/null || exit 1
  published=$(sandbox_docker sandbox.inspect "{\"id\": \"$name\"}" \
    | jq -r --argjson port "$DEMO_SERVER_PORT" '[.ports[] | select(.container == $port and .host_port)][0].host_port')
  url="http://$DEMO_SERVER_HOST:$published/"
  [ -z "$DEMO_SERVER_VIA_WEB" ] || url="//$RUN_ID-$DEMO_SERVER_PORT.{hostport}/"
  demo_server_items ". + [{run_id: \"$RUN_ID\", ref: \"demo\", demo: true, url: \"$url\", port: $DEMO_SERVER_PORT,
    upstream: [\"127.0.0.1\", $published], title: \"The run's checkout, served by $name\"}]"
  echo "🧪 dev-server: $url"
) >>"$DEMO_SERVER_STATE/$RUN_ID.log" 2>&1 &
DEMO_SERVER_PID=$!
echo "🧪 dev-server: starts with the container (log: $DEMO_SERVER_STATE/$RUN_ID.log)"

# demo_server_items and DEMO_SERVER_STATE stay defined for the hook.
on_exit "kill $DEMO_SERVER_PID 2>/dev/null || true; sandbox_docker sandbox.remove '{\"id\": \"sandbox-demo-$RUN_ID\", \"force\": true}' >/dev/null 2>&1 || true; rm -f '$DEMO_SERVER_STATE/$RUN_ID.log'; demo_server_items ."
unset DEMO_SERVER_PORT DEMO_SERVER_VIA_WEB DEMO_SERVER_SETUP DEMO_SERVER_PLUGINS DEMO_SERVER_SPEC DEMO_SERVER_REQUEST DEMO_SERVER_MIRROR DEMO_SERVER_BIND DEMO_SERVER_HOST DEMO_SERVER_PID
