# The stand of 096, sourced by part.sh: clients x and y with a cable each, services `shared` (both may) and `private` (y alone may), Envoy.
. "$(dirname "$0")/../envoy-gateway/stand.sh"
X=1 Y=2 T=8 OUT=9 XOUT=10
chain() { sed "s/@CALLER@/$1/g; s/@SUBNET@/$NET.$2.0/g" "$HERE/config/$3.yaml.in"; }
# listeners "CALLER=K ..." "CALLER=K ...": who has a chain for HTTP, and who one for the raw port
listeners() {
  local c h="" r=""
  for c in $1; do h+=$(chain "${c%=*}" "${c#*=}" chain)$'\n'; done; for c in $2; do r+=$(chain "${c%=*}" "${c#*=}" raw)$'\n'; done
  python3 -I -c 'import sys; t=open(sys.argv[1]).read(); print(t.replace("@CHAINS@\n", sys.argv[2]).replace("@RAW@\n", sys.argv[3]) if sys.argv[3] else t.replace("@CHAINS@\n", sys.argv[2]).split("- \"@type\"")[0] + "- \"@type\"" + t.replace("@CHAINS@\n", sys.argv[2]).split("- \"@type\"")[1])' "$HERE/config/listener-http.yaml.in" "$h" "$r" | put listeners.yaml
}
routes() { # CALLER service...
  local c=$1 h=""; shift
  for s in "$@"; do h+="  - {name: $s, domains: [\"$s\"], routes: [{match: {prefix: /}, route: {cluster: $s, timeout: 0s}}]}"$'\n'; done
  python3 -I -c 'import sys; print(open(sys.argv[1]).read().replace("@CALLER@", sys.argv[2]).replace("@HOSTS@\n", sys.argv[3]))' "$HERE/config/routes.yaml.in" "$c" "$h" | put "routes-$c.yaml"
}
files() { put bootstrap.yaml < "$HERE/config/bootstrap.yaml"; put clusters.yaml < "$HERE/config/clusters.yaml"; routes x shared; routes y shared private; listeners "x=$X y=$Y" "y=$Y"; }
client() { # NAME NET=K.H RUNTIME: plain is root with NET_ADMIN and NET_RAW; sysbox has sudo
  local how="--user 0 --cap-add NET_ADMIN --cap-add NET_RAW"; [ "$3" = sysbox ] && how="--runtime sysbox-runc --user nina"
  docker run -d --name "$P-$1" --network "$P-${2%%=*}" --ip "$NET.${2#*=}" $how -v "$STAND":/s:ro -v "$HERE":/x:ro $IMG sleep infinity >/dev/null
}
root() { local c=$1; shift; in_ "$c" sudo "$@"; }
networks() { cable x $X; cable y $Y; cable trusted $T; outbound out $OUT; outbound xout $XOUT; }
services() { service shared trusted $T.10 -e SAY=for-all; service private trusted $T.11 -e SAY=ONLY-Y -e TCP=5432:ONLY-Y-RAW; }
CABLES="x=$X.2 y=$Y.2 trusted=$T.2 out=$OUT.2"
