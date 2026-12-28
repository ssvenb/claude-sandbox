# shellcheck shell=sh
# Test fixture, enabled ahead of upstream-proxy: plays what is outside the container — an
# upstream that echoes each request back, and the credential proxy in front of it
# holding the credential.
python3 "$PLUGIN_DIR/echo.py" >/var/log/e2e-echo.log 2>&1 &
python3 "$PLUGIN_DIR/credproxy.py" >/var/log/e2e-proxy.log 2>&1 &
for _ in $(seq 100); do [ -s /run/claude-sandbox/token ] && break; sleep 0.1; done
