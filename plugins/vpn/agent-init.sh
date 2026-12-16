# shellcheck shell=sh
# Agent stage: root already brought each service up (root-init.sh), so all that is left is telling
# the agent what it reaches through which — stdout is invisible to it, so that has to go through the
# prompt.

for _vpn_service in ${VPN_SERVICES:-}; do
  case "$_vpn_service" in
    netbird)
      if [ "${NB_ENROLLED:-0}" = 1 ]; then
        printf 'This sandbox is a NetBird peer named %s: private mesh hosts are reachable by their NetBird name, and the peer is removed when the container stops. Reaching a given host still depends on a NetBird access policy allowing this peer.\n' \
          "$NB_PEER_NAME" | agent_brief
        echo "✅ NetBird mesh available as peer $NB_PEER_NAME"
      else
        printf 'This sandbox tried and failed to join its NetBird mesh, so private mesh hosts are NOT reachable.\n' \
          | agent_brief
      fi
      ;;
    anyconnect)
      if [ "${VPN_AC_CONNECTED:-0}" = 1 ]; then
        printf 'This sandbox is connected to the AnyConnect VPN at %s. Routed through it: the networks %s%s. All other traffic (the internet, your API, GitHub, package downloads) leaves outside the VPN, by the container'"'"'s own route.\n' \
          "$VPN_AC_SERVER" "$(echo $VPN_AC_ROUTED | sed 's/ /, /g')" \
          "${VPN_AC_ROUTED_DOMAINS:+; and the names in the domains $(echo $VPN_AC_ROUTED_DOMAINS | sed 's/ /, /g') (with their subdomains), resolved through its DNS servers}" \
          | agent_brief
      else
        printf 'This sandbox tried and failed to connect to the AnyConnect VPN at %s, so what it would route is NOT reachable: the networks %s and the domains %s, and those the server declares.\n' \
          "$VPN_AC_SERVER" "$(echo ${VPN_AC_ROUTES:-none} | sed 's/ /, /g')" "$(echo ${VPN_AC_DOMAINS:-none} | sed 's/ /, /g')" \
          | agent_brief
      fi
      ;;
  esac
done
unset _vpn_service
