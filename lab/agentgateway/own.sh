# Sourced after stand.sh by 087 and later: each container on a network of its own, whose only other member is the gateway (.2; the container is .10).
ALIASES=${ALIASES:-}; NETS=()
RUN="--user 1000:1000 --cap-drop ALL --security-opt no-new-privileges -e HOME=/tmp"
own() { # own NAME OCTET [docker's options] -- COMMAND...: made, and its network noted for `gateway "${NETS[@]}"`
  local n=$1 o=$2 opts=(); shift 2; while [ $# -gt 0 ] && [ "$1" != -- ]; do opts+=("$1"); shift; done; shift
  net "$n" "$o"; NETS+=("$n:$o")
  docker run -d --name "$P-$n" --hostname "$n" --network "$P-$n" --ip "$NET.$o.10" $RUN -v "$HERE":/x:ro "${opts[@]}" $IMG "$@" >/dev/null; }
ownall() { # several at once, one `own` a line on standard input
  local l pids=(); while read -r l; do [ -n "$l" ] || continue; eval "own $l" & pids+=($!); set -- $l; NETS+=("$1:$2"); done; wait "${pids[@]}"; }
lines() { grep -vcE '^\s*(#|$)' "$1"; }
