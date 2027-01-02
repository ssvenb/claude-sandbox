#!/bin/bash
# 090: a network for each container, coming and going beside one running gateway.
N=90; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; trap 'docker network ls -q --filter "name=^$P-more" | xargs -r -n1 -P8 docker network disconnect -f 2>/dev/null; finish' EXIT
sed 's/^/# /' /dev/null > "$WORK/c/none"; echo "{\"services\": {\"sandbox\": \"$NET.1.10:8000\"}, \"containers\": [{\"address\": \"$NET.2.10\", \"kind\": \"driver\", \"run\": \"\"}]}" > "$WORK/state.json"
python3 -c "import json,sys; sys.path.insert(0,'$HERE'); from generate import config; print(json.dumps(config(json.load(open('$WORK/state.json')))))" > "$HERE/config.yaml"; head1 "090 many networks"; log "the generator: $(grep -vcE '^\s*(#|$|""")' "$HERE/generate.py") lines"
ownall <<X
service 1 -- python3 -u /x/service.py
driver 2 -- sleep infinity
X
ALIASES="--alias sandbox" gateway "${NETS[@]}"; rm "$HERE/config.yaml"
export P NET IMG WORK ISO STARTED=$(docker inspect -f '{{.State.StartedAt}}' $P-gw) PYTHONDONTWRITEBYTECODE=1; python3 "$HERE/scale.py"
