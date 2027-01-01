#!/bin/sh
# In the sandbox: our forwarder as every run's container starts it, then Claude Code on it. Needs /sandbox/handed/token and SERVICES.
export SANDBOX_LIB=/usr/local/lib/sandbox SANDBOX_HANDED=/sandbox/handed CREDENTIAL_PROXY_ROOT=/sandbox/routes CLAUDE_SANDBOX_SERVICES=credproxy=$1
mkdir -p $CREDENTIAL_PROXY_ROOT/claude; echo "47920 anthropic 0" > $CREDENTIAL_PROXY_ROOT/claude/routes
. $SANDBOX_LIB/services/credproxy/container/credential-proxy.sh
credential_proxy_forward
export ANTHROPIC_BASE_URL=http://127.0.0.1:47920 CLAUDE_CODE_OAUTH_TOKEN=proxied-on-the-host DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
sleep 1
echo "a plain request through the tunnel: $(curl -s -m 60 -w ' %{http_code}' -H "Authorization: Bearer $CLAUDE_CODE_OAUTH_TOKEN" -d '{"model":"m"}' http://127.0.0.1:47920/v1/messages | cut -c1-200)"
echo "a path the route does not allow: $(curl -s -m 60 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer x" http://127.0.0.1:47920/api/oauth/profile)"
echo "Claude Code: $(cd /tmp && timeout 240 claude -p 'Say hello' --output-format json </dev/null 2>&1 | tail -1 | cut -c1-400)"
echo "the forwarder's log: $(cat ~/.cache/credential-proxy.log 2>/dev/null | tail -2)"
