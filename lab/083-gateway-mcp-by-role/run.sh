#!/bin/bash
# 083: MCP tools by who calls, and by a tool's arguments, by hand and with Claude Code.
N=83; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "083 MCP by role"
ca; cp "$HERE"/*.py "$WORK/pub/"; echo '{"mcpServers":{"orchestrator":{"type":"http","url":"http://gateway:3000/mcp"}}}' > "$WORK/pub/mcp.json"
net lead 1; net coder 2; net other 3; net lead2 4; net svc 8
for s in "orchestrator mcp" "model model"; do set -- $s; docker run -d --name "$P-$1" --network "$P-svc" --network-alias $1 -v "$WORK/pub":/ca:ro $IMG python3 -u /ca/$2.py >/dev/null; done
gateway lead:1 lead2:4 coder:2 other:3 svc:8; CC="-e ANTHROPIC_BASE_URL=http://gateway:3000 -e ANTHROPIC_AUTH_TOKEN=placeholder -e CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 -e DISABLE_AUTOUPDATER=1 -e ENABLE_TOOL_SEARCH=false"   # the last for the model's stand-in, which knows no tool search
session lead 1 "$CC"; session coder 2 "$CC"; session other 3 "$CC"; session lead2 4 "$CC"
cat > "$WORK/pub/m.py" <<'P'
import json, sys, urllib.request
sid = None
def rpc(m, p=None, i=1):
    global sid
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **({"Mcp-Session-Id": sid} if sid else {})}
    try: r = urllib.request.urlopen(urllib.request.Request("http://gateway:3000/mcp", json.dumps({"jsonrpc": "2.0", "method": m, **({"id": i} if i else {}), **({"params": p} if p else {})}).encode(), h), timeout=5)
    except urllib.error.HTTPError as e: return f"HTTP {e.code} {e.read().decode()[:160]}"
    sid = r.headers.get("Mcp-Session-Id") or sid; b = r.read().decode(); d = [l[6:] for l in b.splitlines() if l.startswith("data: {")] or [b]
    return json.loads(d[-1]) if d[-1] else ""
rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "lab", "version": "1"}}); rpc("notifications/initialized", i=None)
l = rpc("tools/list"); print("  sees:", [t["name"] for t in l["result"]["tools"]] if isinstance(l, dict) and "result" in l else l)
def call(n, a): r = rpc("tools/call", {"name": n, "arguments": a}); print(f"  {n} {json.dumps(a)}:", r if isinstance(r, str) else r.get("error", {}).get("message") or r["result"]["content"][0]["text"])
call("start_session", {"role": "coder", "prompt": "x"}); call("start_session", {"role": "researcher", "prompt": "x"}); call("start_session", {"role": "admin", "prompt": "x"}); call("start_session", {"role": ["coder"], "prompt": "x"}); call("start_session", {"prompt": "x"}); call("read_session", {"id": "1"}); call("merge_pull_request", {"number": "1"})
P
chmod 644 "$WORK"/pub/*
for s in lead lead2 coder other; do head2 "$s, by hand"; in_ $s python3 /ca/m.py 2>&1 | tail -9; done
head2 "Claude Code, unchanged, the server in --mcp-config"
cc() { log "$1: $2 -> $(in_ $1 sh -c "cd /tmp && timeout 45 claude -p 'CALL $2' --mcp-config /ca/mcp.json --dangerously-skip-permissions --output-format json </dev/null 2>&1" | tail -1 | grep -oE '"result":"([^"\\]|\\.)*"' | cut -c1-260)"; }
cc lead 'start_session {"role": "coder", "prompt": "x"}' > /tmp/$P.1 & cc lead 'start_session {"role": "admin", "prompt": "x"}' > /tmp/$P.2 & cc lead2 'start_session {"role": "researcher", "prompt": "x"}' > /tmp/$P.5 & cc lead2 'start_session {"role": "coder", "prompt": "x"}' > /tmp/$P.6 & cc coder 'start_session {"role": "coder", "prompt": "x"}' > /tmp/$P.3 & cc coder 'read_session {"id": "7"}' > /tmp/$P.4 & wait $(jobs -p | tail -6); cat /tmp/$P.[1-6]; rm -f /tmp/$P.[1-6]
head2 "what reached the server (tool calls)"; docker logs "$P-orchestrator" 2>&1 | grep tools/call | sort | uniq -c
