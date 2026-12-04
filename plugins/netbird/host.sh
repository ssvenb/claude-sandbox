# shellcheck shell=bash
# Host stage. The container gets only a setup key, which can do nothing but enrol a peer into the
# groups it was minted for — never the NetBird PAT, which can enumerate and manage every peer. The
# authentication NB_AUTH names (auth.json) is either:
#   netbird-pat         the PAT, which stays here: it mints a key for this run alone (single-use,
#                       ephemeral, expiring after NB_KEY_EXPIRY seconds, joining .groups), and the
#                       exit hook deletes that key and the run's peer (host/setup-key.sh).
#   netbird-setup-key   weaker: a key you made, passed in as is. The agent can read it and enrol
#                       more peers with it for as long as it is valid, so make it ephemeral,
#                       short-lived and limited to a narrow group.

# WireGuard needs a tun device and the capability to configure interfaces and routes. Bridge
# networking is deliberately kept (never --network host), so the peer lives in the container's own
# netns and cannot see the host's mesh traffic.
[ -e /dev/net/tun ] || die "netbird needs /dev/net/tun on the host (load the 'tun' kernel module)."
pass_feature tun

# shellcheck source=plugins/netbird/host/setup-key.sh
. "$PLUGIN_DIR/host/setup-key.sh"
netbird_read_auth

# Peer name, as root-init.sh names it: traceable back to this run, and what the teardown deletes.
NB_PEER_NAME="${NB_HOSTNAME:-sandbox-${RUN_ID:?}}"

if [ "$NB_AUTH_TYPE" = netbird-pat ]; then
  netbird_mint_setup_key "$(plugin_config_json '.groups' '[]')" "${NB_KEY_EXPIRY:-600}" "$NB_PEER_NAME"
  on_exit netbird_teardown
  echo "🔑 NetBird: setup key minted for peer $NB_PEER_NAME (single-use, ephemeral, ${NB_KEY_EXPIRY:-600}s)"
  pass_value NB_SETUP_KEY "$_nb_setup_key"
else
  pass_value NB_SETUP_KEY "$_nb_key"
fi
unset _nb_key _nb_setup_key
# Self-hosted management server; unset means NetBird Cloud.
[ -z "$_nb_management_url" ] || pass_value NB_MANAGEMENT_URL "$_nb_management_url"
pass_value NB_HOSTNAME "$NB_PEER_NAME"
