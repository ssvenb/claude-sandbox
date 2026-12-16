#!/bin/sh
# The vpn plugin's AnyConnect service: openconnect's script (--script), in place of the stock
# vpnc-script, run as root with openconnect's variables ($reason, $TUNDEV, INTERNAL_IP4_*,
# CISCO_SPLIT_INC_*, CISCO_IPV6_SPLIT_INC_*, CISCO_SPLIT_DNS, ...). Split tunnel only (AC-10): through
# the tunnel go the networks the server declares split-include, but a default route, and the
# service's routes (VPN_AC_ROUTES), never a default route, so all other traffic keeps the container's
# own; with none of them it routes nothing and leaves /run/vpn/anyconnect.full-tunnel for the root
# stage to stop the run (AC-13). Split DNS (AC-11): a dnsmasq on 127.0.0.1 sends the names of the
# server's split-DNS domains and the service's domains (VPN_AC_DOMAINS) to the server's DNS servers,
# every other name to the container's own resolvers, and resolv.conf names that dnsmasq alone.
# What the server pushes is checked before it is used: an address, a prefix length, a domain name.

set -f  # what the server pushes is split into words, never expanded as globs
STATE=/run/vpn
CONF=/etc/dnsmasq-vpn.conf
DOMAIN_RE='^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*$'

is_v4() { printf '%s\n' "$1" | grep -Eqx '[0-9]{1,3}(\.[0-9]{1,3}){3}'; }
is_v6() { printf '%s\n' "$1" | grep -Eqx '[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*'; }
is_len() { printf '%s\n' "$1" | grep -Eqx '[0-9]{1,3}' && [ "$1" -gt 0 ] && [ "$1" -le "$2" ]; }

# The networks to route: the server's split-include (IPv4, then IPv6), but a default route, then the
# service's own; each once.
networks() {
  i=0
  while [ "$i" -lt "${CISCO_SPLIT_INC:-0}" ] 2>/dev/null; do
    eval "a=\${CISCO_SPLIT_INC_${i}_ADDR:-} l=\${CISCO_SPLIT_INC_${i}_MASKLEN:-}"
    is_v4 "$a" && is_len "$l" 32 && echo "$a/$l"
    i=$((i + 1))
  done
  i=0
  while [ "$i" -lt "${CISCO_IPV6_SPLIT_INC:-0}" ] 2>/dev/null; do
    eval "a=\${CISCO_IPV6_SPLIT_INC_${i}_ADDR:-} l=\${CISCO_IPV6_SPLIT_INC_${i}_MASKLEN:-}"
    is_v6 "$a" && is_len "$l" 128 && echo "$a/$l"
    i=$((i + 1))
  done
  for n in ${VPN_AC_ROUTES:-}; do echo "$n"; done
}

# The domains resolved through the server's DNS: its split-DNS ones, then the service's; each once.
domains() {
  { printf '%s\n' "${CISCO_SPLIT_DNS:-}" | tr ',' '\n'; for d in ${VPN_AC_DOMAINS:-}; do echo "$d"; done; } \
    | while IFS= read -r d; do
        d=$(printf '%s' "${d%.}" | tr 'A-Z' 'a-z')
        printf '%s\n' "$d" | grep -Eq "$DOMAIN_RE" && echo "$d"
      done
}

dns_servers() {
  for s in ${INTERNAL_IP4_DNS:-}; do is_v4 "$s" && echo "$s"; done
  for s in ${INTERNAL_IP6_DNS:-}; do is_v6 "$s" && echo "$s"; done
}

connect() {
  nets=$(networks | awk '!seen[$0]++')
  if [ -z "$nets" ]; then
    : >"$STATE/anyconnect.full-tunnel"
    return 0
  fi
  # A tunnel not brought up routes nothing: the root stage takes it as not connected (AC-14).
  if ! ip link set dev "$TUNDEV" up mtu "${INTERNAL_IP4_MTU:-1399}" \
     || { [ -n "${INTERNAL_IP4_ADDRESS:-}" ] && ! ip addr add "$INTERNAL_IP4_ADDRESS/32" dev "$TUNDEV"; }; then
    : >"$STATE/anyconnect.failed"
    return 0
  fi
  if [ -n "${INTERNAL_IP6_NETMASK:-}" ]; then
    ip -6 addr add "$INTERNAL_IP6_NETMASK" dev "$TUNDEV"
  elif [ -n "${INTERNAL_IP6_ADDRESS:-}" ]; then
    ip -6 addr add "$INTERNAL_IP6_ADDRESS/128" dev "$TUNDEV"
  fi
  # The server itself stays on the container's own route, should a routed network hold it.
  if [ -n "${VPNGATEWAY:-}" ]; then
    family=; case "$VPNGATEWAY" in *:*) family=-6 ;; esac
    via=$(ip $family route get "$VPNGATEWAY" 2>/dev/null | sed -n 's/.* via \([^ ]*\) dev \([^ ]*\).*/\1 \2/p' | head -n 1)
    if [ -n "$via" ]; then
      ip $family route replace "$VPNGATEWAY" via "${via% *}" dev "${via#* }"
      echo "$family $VPNGATEWAY" >"$STATE/anyconnect.gateway"
    fi
  fi
  for n in $nets; do
    case "$n" in
      *:*) ip -6 route replace "$n" dev "$TUNDEV" ;;
      *) ip route replace "$n" dev "$TUNDEV" ;;
    esac
  done
  split_dns
  # Written last and in one step: the root stage waits for it (or the two above) to know how it went.
  printf '%s\n' "$nets" >"$STATE/anyconnect.routed.new"
  mv -f "$STATE/anyconnect.routed.new" "$STATE/anyconnect.routed"
}

split_dns() {
  names=$(domains | awk '!seen[$0]++')
  servers=$(dns_servers | awk '!seen[$0]++')
  [ -n "$names" ] && [ -n "$servers" ] || return 0
  [ -f "$STATE/resolv.conf" ] || cp /etc/resolv.conf "$STATE/resolv.conf"
  own=$(sed -n 's/^[[:space:]]*nameserver[[:space:]]\{1,\}\([^[:space:]]*\).*/\1/p' "$STATE/resolv.conf" | grep -vx '127\.0\.0\.1')
  {
    echo "# The vpn plugin's AnyConnect service: split DNS (AC-11)."
    echo "listen-address=127.0.0.1"
    echo "bind-interfaces"
    echo "no-resolv"
    echo "no-hosts"
    for s in $own; do echo "server=$s"; done
    for d in $names; do
      for s in $servers; do echo "server=/$d/$s"; done
    done
  } >"$CONF"
  if [ -f "$STATE/dnsmasq.pid" ]; then kill "$(cat "$STATE/dnsmasq.pid")" 2>/dev/null; fi
  dnsmasq --conf-file="$CONF" --pid-file="$STATE/dnsmasq.pid" </dev/null >/dev/null 2>&1
  # resolv.conf is a mount of Docker's: rewritten in place, its options and search kept.
  { echo "nameserver 127.0.0.1"; grep -v '^[[:space:]]*nameserver' "$STATE/resolv.conf"; } >/etc/resolv.conf
  printf '%s\n' "$names" >"$STATE/anyconnect.domains"
}

disconnect() {
  if [ -f "$STATE/resolv.conf" ]; then
    cat "$STATE/resolv.conf" >/etc/resolv.conf
    rm -f "$STATE/resolv.conf"
  fi
  if [ -f "$STATE/dnsmasq.pid" ]; then
    kill "$(cat "$STATE/dnsmasq.pid")" 2>/dev/null
    rm -f "$STATE/dnsmasq.pid"
  fi
  rm -f "$CONF"
  if [ -f "$STATE/anyconnect.gateway" ]; then
    read -r family gateway <"$STATE/anyconnect.gateway"
    [ "$family" = "-6" ] || { gateway=$family; family=; }
    ip $family route del "$gateway" 2>/dev/null
    rm -f "$STATE/anyconnect.gateway"
  fi
  # The tunnel's routes go with its device, which openconnect removes.
}

mkdir -p "$STATE"
case "${reason:-}" in
  connect) connect ;;
  disconnect) disconnect ;;
esac
exit 0
