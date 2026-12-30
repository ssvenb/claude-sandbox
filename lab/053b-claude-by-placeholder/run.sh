#!/bin/bash
# 053b / ASM-47 as far as it goes without a real token: Claude Code in an OpenShell sandbox holds only the provider's placeholder in
# CLAUDE_CODE_OAUTH_TOKEN; api.anthropic.com is a stand-in, found by a name server of ours (a supervisor image with one variable) and trusted by
# OpenShell's additional CA. With a real token: REAL=1 CLAUDE_CODE_OAUTH_TOKEN=… ./run.sh, which uses neither. Writes results/run.log.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG=$HERE/results/run.log; : > "$LOG"
WORK=$(mktemp -d); . "$HERE/stand.sh"; REAL=${REAL:-}
[ -n "$REAL" ] || CLAUDE_CODE_OAUTH_TOKEN="sk-ant-oat01-made-up-$(openssl rand -hex 16)"
export CLAUDE_CODE_OAUTH_TOKEN SECRETS="$CLAUDE_CODE_OAUTH_TOKEN"
trap 'stand_down; docker rm -f lab053b-api lab053b-dns >/dev/null 2>&1; rm -rf "$WORK"' EXIT
exec > >(scrub | tee -a "$LOG") 2>&1; log() { echo "$*"; }
stand_images; docker image inspect lab-claude:1 >/dev/null 2>&1 || docker build -q -t lab-claude:1 -f "$HERE/Dockerfile.claude" "$HERE" >/dev/null
log "openshell $OSV, driver from desktop v0.1.15, docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r), $([ -n "$REAL" ] && echo "the real API" || echo "a stand-in for the API")"
if [ -z "$REAL" ]; then
  mkdir "$WORK/x"; cp "$HERE"/*.py "$WORK/x/"; ( cd "$WORK/x"; openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=lab CA" -keyout ca.key -out ca.pem
   openssl req -newkey rsa:2048 -nodes -subj "/CN=api.anthropic.com" -keyout key.pem -out r.csr; printf 'subjectAltName=DNS:api.anthropic.com' > ext
   openssl x509 -req -in r.csr -CA ca.pem -CAkey ca.key -days 2 -extfile ext -out cert.pem ) 2>/dev/null
  chmod 755 "$WORK" "$WORK/x"; chmod 644 "$WORK"/x/*
  docker run -d --name lab053b-api --user 0 -p "$HOSTIP:443:443" -e WANT="$CLAUDE_CODE_OAUTH_TOKEN" -v "$WORK/x":/x:ro $AGENT python3 /x/claude_api.py 0.0.0.0 443 /tmp/api.log /x/cert.pem /x/key.pem >/dev/null
  docker run -d --name lab053b-dns --user 0 -e ZONE=api.anthropic.com=$HOSTIP -p "$HOSTIP:5353:53/udp" -v "$WORK/x":/x:ro $AGENT python3 -u /x/dns.py >/dev/null
  docker build -q -t lab054-supervisor --build-arg DNS="$HOSTIP:5353" -f "$HERE/Dockerfile.supervisor" "$HERE" >/dev/null; SUPERVISOR_IMAGE=lab054-supervisor
  EXTRA='[openshell.supervisor.network]
additional_ca_bundle = "/ca/ca.pem"'; export GWARGS="-v $WORK/x:/ca:ro"
fi
gw_config "$WORK/g.toml" "${EXTRA:-}"; gw_start "$WORK/g.toml" || exit 1
"$OSH" profile import -f "$HERE/claude-subscription.yaml"; "$OSH" provider create --name sub --type claude-subscription --credential CLAUDE_CODE_OAUTH_TOKEN
"$OSH" sandbox create --name c --from lab-claude:1 --policy "$HERE/policy.yaml" --provider sub --env LANG=C.UTF-8 --env DISABLE_AUTOUPDATER=1 --env CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 --no-tty --detach -- sleep infinity 2>&1 | grep -iE 'error|×'
log "in the sandbox: $(sb c sh -c 'echo CLAUDE_CODE_OAUTH_TOKEN=$CLAUDE_CODE_OAUTH_TOKEN')"
log "Claude Code: $(T=420 sb c sh -c 'cd /tmp && timeout 300 claude -p "Say hello" --output-format json </dev/null 2>&1' | tail -1 | cut -c1-600)"
log "a path outside the rules: $(sb c curl -sS -m 30 -w ' %{http_code}' https://api.anthropic.com/api/oauth/profile | tail -1 | cut -c1-200)"
log "another of Claude's hosts: $(sb c curl -sS -m 20 -o /dev/null -w '%{http_code}' https://claude.ai/ | tail -1)"
[ -n "$REAL" ] || { log "== what reached the API's stand-in"; docker exec lab053b-api cat /tmp/api.log | cut -c1-160; }
log "== denials"; "$OSH" logs c --since 15m --source sandbox 2>/dev/null | grep -iE 'DENIED' | cut -c1-220 | sort -u -k3 | tail -6
