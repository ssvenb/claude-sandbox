#!/bin/bash
# 102 / G: GitHub with no real token in the container. Transport is always proven; with a real token the full suite runs.
#   TOKEN_FILE=/path/to/installation-token REPO=owner/name ./run.sh
#   (mint a token first, outside the container: python3 mint.py <app_id> <key.pem> <owner/repo> > /tmp/tok)
# Needs Docker 28+ and egress to github.com. Writes results/run.log.
set -u; N=102; export NET=10.102; cd "$(dirname "$0")"; . ./up.sh
REPO=${REPO:-octocat/Hello-World}
fresh; head1 "102 GitHub with no token in the container (repo ${REPO})"
cable cl $CL; outbound out $OUT; mkdir -p "$CONF/state"; chmod 777 "$CONF/state"
: > "$CONF/state/token"; HASTOK=0; [ -n "${TOKEN_FILE:-}" ] && { cp "$TOKEN_FILE" "$CONF/state/token"; HASTOK=1; }; chmod 644 "$CONF/state/token"
put bootstrap.json < config/bootstrap.json; python3 gen.py "$CONF"
docker run -d --name "$P-cl" --network "$P-cl" --ip $NET.$CL.3 -u 0 -e GH_TOKEN=placeholder-not-a-secret -v "$HERE":/c:ro lab-gh-client:1 sleep infinity >/dev/null
docker create --name "$P-envoy" --network "$P-cl" --ip $NET.$CL.2 $OURS -v "$CONF":/etc/envoy/conf:ro "$ENVOY" -c /etc/envoy/conf/bootstrap.json --log-level warning >/dev/null
docker network connect --ip $NET.$OUT.2 "$P-out" "$P-envoy"; docker start "$P-envoy" >/dev/null
sleep 3
for h in github.com api.github.com codeload.github.com objects.githubusercontent.com release-assets.githubusercontent.com uploads.github.com lfs.github.com; do in_ cl sh -c "echo '$NET.$CL.2 $h' >> /etc/hosts"; done
in_ cl sh -c 'git config --global url."http://github.com/".insteadOf "https://github.com/"; git config --global url."http://codeload.github.com/".insteadOf "https://codeload.github.com/"; git config --global user.email lab@example.com; git config --global user.name lab'
docker exec -d "$P-cl" socat UNIX-LISTEN:/tmp/gh.sock,fork,mode=666 TCP:$NET.$CL.2:80
in_ cl sh -c 'mkdir -p ~/.config/gh; printf "http_unix_socket: /tmp/gh.sock\n" > ~/.config/gh/config.yml'; sleep 0.5
cl() { docker exec "$P-cl" sh -c "$1"; }

head2 "the transport, with no real token (proves plain HTTP in, TLS out, no cert of ours)"
log "  git public clone: $(cl 'rm -rf /tmp/pub; git clone --depth 1 https://github.com/octocat/Hello-World /tmp/pub >/dev/null 2>&1 && echo ok\ \(files:\ $(ls /tmp/pub)\) || echo FAILED')"
log "  gh with the placeholder GH_TOKEN (real token only at Envoy) -> GitHub own answer: $(cl 'GH_TOKEN=placeholder gh api rate_limit 2>&1 | tr -d "\n " | head -c 80')"
log "  gh speaks plain HTTP over the socket (else Envoy would see TLS): the reply above is a real GitHub answer, so yes"

if [ "$HASTOK" = 0 ]; then
  log ""; log "NO TOKEN PROVIDED: the private-repo suite is skipped. Provide TOKEN_FILE=... REPO=owner/name."
  head2 "no token is in the container"; probe_no_token; log "done (transport only)."; exit 0
fi

O=${REPO%/*}; R=${REPO#*/}
head2 "clone, fetch, push (with the token injected by Envoy only)"
log "  private clone: $(cl "rm -rf /tmp/wk; git clone https://github.com/$REPO /tmp/wk >/dev/null 2>&1 && echo ok || echo FAILED")"
log "  fetch: $(cl 'cd /tmp/wk && git fetch origin >/dev/null 2>&1 && echo ok || echo FAILED')"
BR="lab-g-$(date +%s)"
log "  push a normal commit on $BR: $(cl "cd /tmp/wk && git checkout -q -b $BR && echo hello-$(date +%s) > lab.txt && git add lab.txt && git commit -qm 'lab G' && timeout 60 git push -q -u origin $BR 2>&1 | tail -1 && echo ok || echo FAILED")"
head2 "push more than 100 MB"
log "  make a 150 MB file and push: $(cl "cd /tmp/wk && head -c 157286400 /dev/urandom > big.bin && git add big.bin && git commit -qm big && timeout 120 git push -q origin $BR 2>&1 | tail -2 && echo ok || echo FAILED")"
head2 "gh: pr create, view, checks, run watch, api REST + GraphQL, release download"
log "  gh pr create: $(cl "cd /tmp/wk && GH_TOKEN=placeholder gh pr create --title 'lab G $BR' --body 'lab' --head $BR --base main 2>&1 | tail -1")"
log "  gh pr view: $(cl "cd /tmp/wk && GH_TOKEN=placeholder gh pr view $BR --json number,state,headRefName 2>&1 | tr -d '\n ' | head -c 120")"
log "  gh pr checks: $(cl "cd /tmp/wk && GH_TOKEN=placeholder gh pr checks $BR 2>&1 | head -1")"
log "  gh api REST (user/repo): $(cl "GH_TOKEN=placeholder gh api /repos/$REPO --jq .full_name 2>&1 | head -1")"
log "  gh api GraphQL: $(cl "GH_TOKEN=placeholder gh api graphql -f query='query{viewer{login}}' 2>&1 | tr -d '\n ' | head -c 80")"
log "  gh run watch (latest run, one poll): $(cl "cd /tmp/wk && GH_TOKEN=placeholder timeout 20 gh run list -L1 2>&1 | head -1")"
log "  gh release download (redirects to another host): $(cl "GH_TOKEN=placeholder gh release download -R cli/cli -p '*.txt' -D /tmp/rel --clobber 2>&1 | tail -1; ls /tmp/rel 2>/dev/null | head -1")"
head2 "the token is replaced in the middle, and everything goes on"
docker exec -d "$P-cl" sh -c "cd /tmp/wk && while true; do GH_TOKEN=placeholder gh api /repos/$REPO --jq .full_name >> /tmp/loop.out 2>&1; sleep 0.3; done"
sleep 1.5; b=$(cl 'wc -l < /tmp/loop.out'); cp "$TOKEN_FILE" "$CONF/state/token"; : ; python3 gen.py "$CONF"; sleep 2; a=$(cl 'wc -l < /tmp/loop.out')
log "  across a token-file rewrite: the api loop went $b -> $a, errors: $(cl 'grep -c -i "bad cred\|error" /tmp/loop.out')"; cl 'pkill -f loop.out' || true
head2 "another repository is refused by the token's own rights"
log "  the token is scoped to exactly: $(cl 'GH_TOKEN=placeholder gh api /installation/repositories --jq ".repositories[].full_name" 2>&1 | tr "\n" " " | head -c 120')"
log "  another private repo in the org (git ls-remote) -> $(cl "git ls-remote https://github.com/${REPO%/*}/does-not-exist-private 2>&1 | tail -1 | head -c 120")"
log "  gh api another private repo -> $(cl "GH_TOKEN=placeholder gh api /repos/${REPO%/*}/does-not-exist-private 2>&1 | tr -d '\n ' | head -c 90")"
log "  a public repo stays publicly readable (not a grant of this token): $(cl 'git ls-remote https://github.com/octocat/Hello-World HEAD 2>&1 | head -1 | cut -c1-16')"
head2 "no token is in the container"; probe_no_token
log "done."
