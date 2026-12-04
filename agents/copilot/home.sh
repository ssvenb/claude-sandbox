# shellcheck shell=bash
# Home stage, before the plugins' (src/interfaces/agent/host/agents.sh). COPILOT_HOME_MOUNT (default on):
# hand the agent a copy of your Copilot CLI config directory, without its credentials: the login
# `copilot login` stored in config.json is taken out of the copy, and stays on this machine, where
# the credential proxy adds it to Copilot's requests (host.sh). A copy, not the directory itself: whatever the agent wrote into
# your own ~/.copilot (an MCP server, a hook) would run on this machine the next time Copilot starts
# here. The copy is the run's own, so a resumed run finds its session in it again (session-state/);
# nothing of it comes back to yours.
case "${COPILOT_HOME_MOUNT:-1}" in
  1|true|yes|on) ;;
  0|false|no|off) return 0 ;;
  *) die "COPILOT_HOME_MOUNT must be 0 or 1 (got: $COPILOT_HOME_MOUNT)" ;;
esac
# host.sh: Copilot runs with your login, through the proxy.
COPILOT_HOME_LOGIN=1

COPILOT_HOME_SRC=${COPILOT_HOME_DIR:-$HOME/.copilot}
[ -d "$COPILOT_HOME_SRC" ] || die "copilot: there is no Copilot config directory at $COPILOT_HOME_SRC (COPILOT_HOME_DIR), or turn COPILOT_HOME_MOUNT off."
COPILOT_HOME_RUN="${XDG_STATE_HOME:-$HOME/.local/state}/claude-sandbox/copilot-home/$RUN_ID"

# All but the run's own sessions goes, so the next start copies it afresh.
copilot_home_prune() {
  find "$COPILOT_HOME_RUN" -mindepth 1 -maxdepth 1 ! -name session-state -exec rm -rf -- {} +
}

mkdir -p -m 700 "$(dirname "$COPILOT_HOME_RUN")"
# A real directory, whatever a previous container of the run left there.
if [ -L "$COPILOT_HOME_RUN" ] || { [ -e "$COPILOT_HOME_RUN" ] && [ ! -d "$COPILOT_HOME_RUN" ]; }; then rm -f -- "$COPILOT_HOME_RUN"; fi
mkdir -p -m 700 "$COPILOT_HOME_RUN"
copilot_home_prune
(
  shopt -s dotglob nullglob
  for entry in "$COPILOT_HOME_SRC"/*; do
    case "${entry##*/}" in
      session-state|config.json) ;;
      *) cp -a -- "$entry" "$COPILOT_HOME_RUN/" || exit 1 ;;
    esac
  done
) || die "copilot: could not copy $COPILOT_HOME_SRC to $COPILOT_HOME_RUN"
# Your settings, without the tokens a plain-text login keeps in them. One that cannot be read as
# JSON is left out rather than copied whole.
if [ -f "$COPILOT_HOME_SRC/config.json" ]; then
  python3 "$AGENT_DIR/host/strip-config.py" "$COPILOT_HOME_SRC/config.json" "$COPILOT_HOME_RUN/config.json" \
    || echo "⚠️  copilot: $COPILOT_HOME_SRC/config.json is not JSON this can read; the run starts without your settings." >&2
fi

pass_mount "$COPILOT_HOME_RUN" /home/node/.copilot
on_exit copilot_home_prune
