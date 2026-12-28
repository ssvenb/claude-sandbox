# shellcheck shell=sh
# The vpn plugin's NetBird service, root stage (sourced by root-init.sh): bring this sandbox's own
# NetBird client up before the agent starts; creating the WireGuard interface needs root. The setup
# key the host minted for this run (single-use, ephemeral, expiring, limited to the configured
# groups) is in a file of its own in /run/credentials, never in a variable (NB-14), so it sits in no
# environment, to be printed or committed by mistake.

# Peer name in the dashboard: traceable back to this run. DNS-safe, like RUN_ID.
NB_PEER_NAME="${NB_HOSTNAME:-sandbox-${RUN_ID:-$(openssl rand -hex 3)}}"
export NB_PEER_NAME

netbird service run >/var/log/netbird.log 2>&1 &
for _ in $(seq 1 30); do [ -S /var/run/netbird.sock ] && break; sleep 0.5; done

# NetBird makes its own resolver the container's only one, and an account may have a DNS server for every name:
# the services' names, which Docker's resolver alone knows (NET-02), would lead nowhere. So a dnsmasq takes the
# questions at the address NetBird writes into resolv.conf: names without a dot go to the container's own
# resolvers, every other to NetBird's, which listens beside it. Not at 127.0.0.1, which is the AnyConnect service's.
_nb_dns=127.0.0.2
{
  printf 'listen-address=%s\nbind-interfaces\nno-resolv\nno-hosts\nserver=%s#5053\n' "$_nb_dns" "$_nb_dns"
  sed -n 's|^[[:space:]]*nameserver[[:space:]]\{1,\}\([^[:space:]]*\).*|server=//\1|p' /etc/resolv.conf
} >/etc/dnsmasq-netbird.conf
if ! dnsmasq --conf-file=/etc/dnsmasq-netbird.conf --pid-file=/run/dnsmasq-netbird.pid; then
  _nb_dns=""
  warn "vpn: NetBird: no resolver of the container's own beside NetBird's: the sandbox's services may not be found by their names"
fi

if netbird up --setup-key "$(cat /run/credentials/netbird-setup-key)" --hostname "$NB_PEER_NAME" \
     ${_nb_dns:+--dns-resolver-address "$_nb_dns:5053"} ${NB_MANAGEMENT_URL:+--management-url "$NB_MANAGEMENT_URL"}; then
  echo "✅ NetBird peer enrolled as $NB_PEER_NAME"
  export NB_ENROLLED=1
else
  # Not worth aborting the run over: the agent may have work that never touches the mesh, and peers
  # often only become reachable once a policy is applied elsewhere.
  warn "vpn: NetBird enrollment failed — see /var/log/netbird.log (continuing without the mesh)"
  export NB_ENROLLED=0
fi
unset _nb_dns
