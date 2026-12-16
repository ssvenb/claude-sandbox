# shellcheck shell=sh
# The vpn plugin's AnyConnect service, root stage (sourced by root-init.sh): connect to the server on
# the session of the host's login (AC-01). /run/credentials/anyconnect-session holds what the login
# gave (AC-08): the cookie, which goes to openconnect on its stdin alone, never on a command line or in
# a variable; the server's URL; and its certificate's fingerprint, the only certificate connected to
# (AC-09). anyconnect-script.sh, openconnect's script in place of the stock vpnc-script, routes only
# the server's split-include networks and the service's routes through the tunnel (AC-10) and
# resolves only the split-DNS domains and the service's domains through the server's DNS (AC-11).
# openconnect runs --script with `/bin/sh -c`, and the image leaves files outside a plugin's bin/
# read-only (444), so the script goes to /bin/sh rather than being run as a program.

_vpn_ac_session=/run/credentials/anyconnect-session
mkdir -p /run/vpn
rm -f /run/vpn/anyconnect.full-tunnel /run/vpn/anyconnect.routed /run/vpn/anyconnect.domains /run/vpn/anyconnect.pid \
  /run/vpn/anyconnect.failed
_vpn_ac_url=$(sed -n 's/^CONNECT_URL=//p' "$_vpn_ac_session" 2>/dev/null || true)
_vpn_ac_fingerprint=$(sed -n 's/^FINGERPRINT=//p' "$_vpn_ac_session" 2>/dev/null || true)
_vpn_ac_resolve=$(sed -n 's/^RESOLVE=//p' "$_vpn_ac_session" 2>/dev/null || true)
export VPN_AC_CONNECTED=0 VPN_AC_ROUTED="" VPN_AC_ROUTED_DOMAINS=""

# Whether process $1 is up: a zombie no one reaps (openconnect's parent is gone) is not.
_vpn_ac_alive() {
  case "$(sed 's/.*) //' "/proc/$1/stat" 2>/dev/null)" in ""|Z*|X*) return 1 ;; esac
}

# Stop the openconnect left in the background (SIGTERM: it logs the session off, its script disconnects).
_vpn_ac_stop() {
  _vpn_ac_pid=$(cat /run/vpn/anyconnect.pid 2>/dev/null || true)
  if [ -n "$_vpn_ac_pid" ]; then
    kill -TERM "$_vpn_ac_pid" 2>/dev/null || true
    for _ in $(seq 1 25); do _vpn_ac_alive "$_vpn_ac_pid" || break; sleep 0.2; done
    kill -KILL "$_vpn_ac_pid" 2>/dev/null || true
  fi
}

# openconnect (9.x) goes to the background, exiting 0, once the session is up, and only then creates
# the tunnel and runs its script with reason=connect: wait (up to 30 s) for the script to leave how it
# went (anyconnect.routed, .full-tunnel or .failed), while openconnect is still up.
_vpn_ac_configured() {
  _vpn_ac_pid=$(cat /run/vpn/anyconnect.pid 2>/dev/null || true)
  for _ in $(seq 1 150); do
    if [ -f /run/vpn/anyconnect.routed ] || [ -f /run/vpn/anyconnect.full-tunnel ] || [ -f /run/vpn/anyconnect.failed ]; then
      break
    fi
    [ -n "$_vpn_ac_pid" ] && _vpn_ac_alive "$_vpn_ac_pid" || break
    sleep 0.2
  done
  [ -f /run/vpn/anyconnect.full-tunnel ] || [ -s /run/vpn/anyconnect.routed ]
}

if [ -n "$_vpn_ac_url" ] && [ -n "$_vpn_ac_fingerprint" ] \
   && sed -n 's/^COOKIE=//p' "$_vpn_ac_session" \
      | timeout 60 openconnect --protocol=anyconnect --non-inter --cookie-on-stdin \
          --servercert "$_vpn_ac_fingerprint" ${_vpn_ac_resolve:+--resolve "$_vpn_ac_resolve"} \
          --script "/bin/sh $PLUGIN_DIR/container/anyconnect-script.sh" --pid-file /run/vpn/anyconnect.pid --background \
          -- "$_vpn_ac_url" >>/var/log/openconnect.log 2>&1 \
   && { _vpn_ac_configured || { _vpn_ac_stop; false; }; }; then
  if [ -f /run/vpn/anyconnect.full-tunnel ]; then
    # Nothing to route but everything (AC-13): disconnect, having routed nothing, and stop the run.
    _vpn_ac_stop
    echo "❌ AnyConnect: the server $VPN_AC_SERVER pushes a full tunnel (no split-include network), and the AnyConnect service's routes are empty: list in routes the networks to reach through the VPN; the sandbox routes no other traffic through it." >&2
    exit 1
  fi
  VPN_AC_CONNECTED=1
  VPN_AC_ROUTED=$(tr '\n' ' ' </run/vpn/anyconnect.routed 2>/dev/null || true)
  VPN_AC_ROUTED_DOMAINS=$(tr '\n' ' ' </run/vpn/anyconnect.domains 2>/dev/null || true)
  echo "✅ AnyConnect connected to $VPN_AC_SERVER, routing $VPN_AC_ROUTED"
else
  # Not worth aborting the run over (AC-14): the agent may have work that never touches the VPN.
  echo "⚠️  AnyConnect could not connect to ${VPN_AC_SERVER:-its server} — see /var/log/openconnect.log (continuing without it)"
fi
unset _vpn_ac_session _vpn_ac_url _vpn_ac_fingerprint _vpn_ac_resolve _vpn_ac_pid
unset -f _vpn_ac_alive _vpn_ac_stop _vpn_ac_configured
