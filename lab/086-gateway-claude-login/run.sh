#!/bin/bash
# 086: Claude Code with a placeholder, its login added at the gateway. Without a real token against a stand-in of Anthropic's API under its own name.
# With one: REAL=1 CLAUDE_TOKEN_FILE=<a file with the output of `claude setup-token`> ./run.sh. The token stays in the gateway's directory and is in no output.
N=86; HERE=$(cd "$(dirname "$0")" && pwd); [ -z "${REAL:-}" ] || LOG=$HERE/results/real.log; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "086 Claude's login, $([ -n "${REAL:-}" ] && echo "the real API" || echo "a stand-in of the API")"
ca; net a 1; net b 2; net out 9 ""
if [ -n "${REAL:-}" ]; then tr -d ' \n' < "$CLAUDE_TOKEN_FILE" > "$WORK/c/claude.token"; else
  printf 'sk-ant-oat01-made-up-%s' "$(openssl rand -hex 16)" > "$WORK/c/claude.token"; mkdir "$WORK/x"; cp "$HERE/claude_api.py" "$WORK/x/"
  openssl req -newkey rsa:2048 -nodes -subj "/CN=api.anthropic.com" -keyout "$WORK/x/key.pem" -out "$WORK/r" 2>/dev/null; echo "subjectAltName=DNS:api.anthropic.com" > "$WORK/e"
  openssl x509 -req -in "$WORK/r" -CA "$WORK/c/ca.pem" -CAkey "$WORK/c/ca.key" -days 2 -extfile "$WORK/e" -out "$WORK/x/cert.pem" 2>/dev/null; chmod 755 "$WORK/x"; chmod 644 "$WORK"/x/*
  docker run -d --name "$P-api" --network "$P-out" --network-alias api.anthropic.com --user 0 -e WANT="$(cat "$WORK/c/claude.token")" -v "$WORK/x":/x:ro $IMG python3 /x/claude_api.py 0.0.0.0 443 /tmp/api.log /x/cert.pem /x/key.pem >/dev/null
  GWARGS="-v $WORK/pub/bundle.pem:/etc/ssl/certs/ca-certificates.crt:ro"
fi
export GWARGS=${GWARGS:-}; gateway a:1 b:2 out
E="-e HTTPS_PROXY=http://gateway:3000 -e CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-placeholder -e CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 -e DISABLE_AUTOUPDATER=1"; session a 1 "$E"; session b 2 "$E"
log "in the session: $(in_ a sh -c 'echo CLAUDE_CODE_OAUTH_TOKEN=$CLAUDE_CODE_OAUTH_TOKEN')"
cl() { in_ $1 sh -c 'cd /tmp && timeout 45 claude -p "Answer with the word pong" --output-format json </dev/null 2>&1' | tail -1 | grep -oE '"(is_error|api_error_status|result)":("([^"\\]|\\.)*"|[^,]*)' | tr '\n' ' ' | cut -c1-300; }
log "a, allowed: $(cl a)" & log "b, not allowed: $(cl b)" & wait $(jobs -p | tail -2)
log "a path outside the rule: $(in_ a curl -s -m 5 -o /dev/null -w '%{http_code}' https://api.anthropic.com/api/oauth/profile)"
log "the real token in the session's environment or files: $(in_ a sh -c 'env; cat /proc/[0-9]*/environ /ca/* 2>/dev/null; grep -rs oat01 /tmp' | grep -cF "$(cat "$WORK/c/claude.token")") times; in the gateway's log: $(docker logs "$P-gw" 2>&1 | grep -cF "$(cat "$WORK/c/claude.token")")"
[ -n "${REAL:-}" ] || { head2 "what reached the API's stand-in"; docker exec "$P-api" cat /tmp/api.log | cut -c1-120 | sort | uniq -c; }
