# shellcheck shell=sh
# Root stage: fold the mounted certificates into the container's trust store. Priority 1, so every
# later stage (an enrolment in a private network, the clone, the agent itself) already trusts the proxy.

# update-ca-certificates only reads *.crt and only understands PEM, but a host store may hold
# DER-encoded certificates under a .crt name — which it accepts and then silently emits an unusable
# bundle entry for. Convert whatever each file actually is.
_ca_count=0
for _src in /opt/ca-certs/*; do
  [ -f "$_src" ] || continue
  _dst="/usr/local/share/ca-certificates/$(basename "$_src" | sed 's/\.[^.]*$//').crt"
  if openssl x509 -in "$_src" -out "$_dst" 2>/dev/null \
     || openssl x509 -inform DER -in "$_src" -out "$_dst" 2>/dev/null; then
    _ca_count=$((_ca_count + 1))
  else
    warn "ca-certs: skipping $_src: not a certificate openssl can read"
  fi
done
unset _src _dst

# Noisy on stderr ("skipping duplicate certificate") whenever the host store overlaps Debian's own,
# which is the normal case — quiet it, but let a real failure surface.
update-ca-certificates >/dev/null 2>&1 || warn "ca-certs: update-ca-certificates failed; the agent's tools may not trust the host's certificates"

# Node ignores the system store, so both CLIs need this pointer too; the Python variables cover pip
# and other Python tools. The exports survive the `setpriv` handoff to `node`.
export NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt
export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
export REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt

echo "✅ Trust store: added $_ca_count extra CA certificate(s)"
unset _ca_count
