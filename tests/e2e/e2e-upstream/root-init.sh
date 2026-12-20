# shellcheck shell=sh
# Test fixture, enabled ahead of upstream-proxy: plays the HOST half run.sh would start — an
# upstream that echoes each request back, and the core credential proxy (proxy.py) in front of it
# holding the credential.
python3 "$PLUGIN_DIR/echo.py" >/var/log/e2e-echo.log 2>&1 &
# credential_proxy_serve mounts the proxy's sandbox/ socket directory at
# /run/credential-proxy/upstream-proxy; a link stands in.
mkdir -p /run/e2e-proxy /run/credential-proxy
ln -sfn /run/e2e-proxy/sandbox /run/credential-proxy/upstream-proxy
printf '[{"name": "api", "port": 8099, "upstream": "http://127.0.0.1:9000",
          "auth": {"credential": "e2e"}}]' >/tmp/e2e-routes.json
(umask 077; printf '{"e2e": {"type": "api-key", "key": "upstream-secret"}}' >/tmp/e2e-auth.json)
python3 /opt/e2e/src/services/credproxy/host/proxy.py --auth-file /tmp/e2e-auth.json \
  /tmp/e2e-routes.json /run/e2e-proxy >/var/log/e2e-proxy.log 2>&1 &
for _ in $(seq 50); do [ -S /run/credential-proxy/upstream-proxy/api.sock ] && break; sleep 0.1; done
