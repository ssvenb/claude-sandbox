#!/bin/bash
# 050 / ASM-79: open internet by a forward proxy of ours as one allowed tcp host, GitHub and a model host by
# OpenShell's rules with a provider's credential. Needs GH_TOKEN (any token that reads $REPO). Writes results/run.log.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG=$HERE/results/run.log; : > "$LOG"
WORK=$(mktemp -d); . "$HERE/stand.sh"
REPO=${REPO:-ssvenb/claude-sandbox}; GH_TOKEN=${GH_TOKEN:-$(gh auth token)}; export GH_TOKEN
export MODEL_API_KEY=lab-model-key-$RANDOM$RANDOM; export SECRETS="$GH_TOKEN
$MODEL_API_KEY"
down() { docker rm -f lab050-fwd lab050-model lab050-private >/dev/null 2>&1; stand_down; rm -rf "$WORK"; }
trap down EXIT
exec > >(scrub | tee -a "$LOG") 2>&1; log() { echo "$*"; }
stand_images; log "openshell $OSV, driver from desktop v0.1.15, docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"

# the model host's stand-in, with a certificate of a private CA; the forward proxy; a private web server
mkdir "$WORK/m"; ( cd "$WORK/m"; openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=lab CA" -keyout ca.key -out ca.pem \
  && openssl req -newkey rsa:2048 -nodes -subj "/CN=host.openshell.internal" -keyout key.pem -out r.csr \
  && printf 'subjectAltName=DNS:host.openshell.internal' > ext && openssl x509 -req -in r.csr -CA ca.pem -CAkey ca.key -days 2 -extfile ext -out cert.pem ) 2>/dev/null
chmod 644 "$WORK"/m/*; chmod 755 "$WORK"; cp "$HERE/model.py" "$HERE/fwdproxy.py" "$WORK/m/"
docker run -d --name lab050-model -p "$HOSTIP:8443:8443" -e MODEL_KEY="$MODEL_API_KEY" -v "$WORK/m":/x:ro $AGENT python3 /x/model.py >/dev/null
docker run -d --name lab050-fwd -p "$HOSTIP:3128:3128" -v "$WORK/m":/x:ro $AGENT python3 -u /x/fwdproxy.py 0.0.0.0:3128 >/dev/null
docker run -d --name lab050-private $AGENT python3 -m http.server 8000 >/dev/null
PRIV=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' lab050-private)

mkdir -p "$WORK/gwca"; cp "$WORK/m/ca.pem" "$WORK/gwca/"
gw_config "$WORK/gateway.toml" '[openshell.supervisor.network]
additional_ca_bundle = "/ca/ca.pem"'
GWARGS="-v $WORK/gwca:/ca:ro" gw_start "$WORK/gateway.toml" || exit 1
for p in github-lab model-lab; do sed "s#@REPO@#$REPO#" "$HERE/$p.yaml" > "$WORK/$p.yaml"; "$OSH" profile import -f "$WORK/$p.yaml"; done
"$OSH" provider create --name gh1 --type github-lab --credential GH_TOKEN
"$OSH" provider create --name model1 --type model-lab --credential MODEL_API_KEY
docker build -q -t lab050-agent - >/dev/null <<D
FROM $AGENT
USER 0
RUN printf '%s\n' '$(base64 -w0 < "$HERE/agent-start.sh")' | base64 -d > /usr/local/bin/agent-start && chmod 755 /usr/local/bin/agent-start
USER 1000:1000
D
"$OSH" sandbox create --name a --from lab050-agent --policy "$HERE/policy-no-skip.yaml" --provider gh1 --provider model1 --no-tty --detach -- agent-start sh -c 'env | grep -i proxy > /tmp/seen; exec sleep infinity'
created a; log "sandbox: $("$OSH" sandbox get a | grep -iE 'phase|ready' | head -2 | tr -s ' ' | tr '\n' ' ')"
P='. /sandbox/proxy.env;'

log ""; log "== (0) what the sandbox holds"
log "$(sb a sh -c 'echo "user $(id -u), uses GH_TOKEN=$GH_TOKEN MODEL_API_KEY=$MODEL_API_KEY"; echo "started by the start script:"; cat /tmp/seen; echo "a command by exec has proxy variables: $(env | grep -ic _proxy)"')"

log ""; log "== the proxy's endpoint with protocol: tcp alone: $(sb a sh -c "$P curl -sS -m 40 -o /dev/null -w '%{http_code}' https://example.com/" | tail -1)"
"$OSH" logs a --since 5m --source sandbox 2>/dev/null | grep -m1 'request-target' | cut -c1-240
"$OSH" policy set a --policy "$HERE/policy.yaml" --wait 2>&1 | tail -1
log "== with tls: skip as well (a live change of the policy): $(sb a sh -c "$P curl -sS -m 30 -o /dev/null -w '%{http_code}' https://example.com/" | tail -1)"
log ""; log "== (1) 20 public hosts the policy does not name, over HTTPS, by the proxy"
sb a sh -c "$P"' for h in example.com www.wikipedia.org pypi.org registry.npmjs.org crates.io deb.debian.org www.python.org nodejs.org go.dev www.rust-lang.org www.kernel.org www.gnu.org stackoverflow.com developer.mozilla.org www.debian.org hub.docker.com quay.io gitlab.com www.cloudflare.com www.w3.org; do (curl -s -o /dev/null -m 40 -w "$h %{http_code}\n" https://$h/ || echo "$h failed") & done; wait' | sort | tee "$WORK/hosts"
log "answered: $(grep -cE ' [1-5][0-9][0-9]$' "$WORK/hosts") of 20"
log "other programs by the same rule: python $(sb a sh -c "$P python3 -c 'import urllib.request as u; print(u.urlopen(\"https://pypi.org/simple/pip/\",timeout=40).status)'" | tail -1), git $(sb a sh -c "$P git ls-remote https://gitlab.com/gitlab-org/gitlab-runner.git HEAD" | tail -1 | cut -c1-60)"

log ""; log "== (2) GitHub by OpenShell, with a placeholder"
log "installation's repositories (needs a token): $(sb a sh -c "$P gh api installation/repositories -q .total_count" | tail -1)"
log "gh api user: $(sb a sh -c "$P gh api user -q .login" | tail -2 | tr '\n' ' ')"
log "gh api repos/$REPO: $(sb a sh -c "$P gh api repos/$REPO -q .full_name" | tail -1)"
# the login is sent unasked: git asks its credential helper only after a 401, which GitHub does not send for a public repository
clone() { sb a sh -c "$P cd /tmp && rm -rf r && GIT_CURL_VERBOSE=1 git -c http.extraHeader=\"Authorization: Basic \$(printf 'x-access-token:%s' \"$1\" | base64 -w0)\" clone -q --depth 1 https://github.com/$REPO.git r 2>/tmp/v; grep -E '^(> |=> Send header: )?(GET|POST) /|^(< |<= Recv header: )?HTTP/|fatal' /tmp/v | tr -d '\r' | cut -c1-110 | tr '\n' ';'; git -C r log -1 --format='cloned %h' 2>/dev/null || echo 'not cloned'" | tail -1; }
log "git clone that sends the placeholder: $(clone '$GH_TOKEN')"
log "git clone that sends a wrong token: $(clone wrong)"
log "the repository is $(curl -s -o /dev/null -w '%{http_code}' https://github.com/$REPO | sed 's/200/public: this is not the private clone that the assumption asks for/; s/404/private/')"
log "same host, basic auth forced, right token by placeholder: $(sb a sh -c "$P curl -s -o /dev/null -w '%{http_code}' -u x-access-token:\$GH_TOKEN 'https://github.com/$REPO.git/info/refs?service=git-upload-pack'" | tail -1)   with a wrong token: $(sb a sh -c "$P curl -s -o /dev/null -w '%{http_code}' -u x-access-token:wrong 'https://github.com/$REPO.git/info/refs?service=git-upload-pack'" | tail -1)"
log "a path outside the rules, /repos/cli/cli: $(sb a sh -c "$P curl -s -m 40 -w ' %{http_code}' https://api.github.com/repos/cli/cli" | tail -1 | cut -c1-260)"
log "a write, POST /repos/$REPO/issues: $(sb a sh -c "$P curl -s -m 40 -w ' %{http_code}' -X POST -d '{}' https://api.github.com/repos/$REPO/issues" | tail -1 | cut -c1-260)"
log "GitHub by our proxy instead, placeholder only: $(sb a sh -c "$P unset NO_PROXY no_proxy; curl -s -m 40 -w ' %{http_code}' -H \"Authorization: Bearer \$GH_TOKEN\" https://api.github.com/installation/repositories" | tr -d '\n' | tail -c 160)"

log ""; log "== (3) the model's host"
log "with the placeholder: $(sb a sh -c "$P curl -s -m 40 -w ' %{http_code}' -H \"x-api-key: \$MODEL_API_KEY\" -d '{}' https://host.openshell.internal:8443/v1/messages" | tr -d '\n')"
log "without a key: $(sb a sh -c "$P curl -s -m 40 -w ' %{http_code}' -d '{}' https://host.openshell.internal:8443/v1/messages" | tr -d '\n')"
log "another path: $(sb a sh -c "$P curl -s -m 40 -w ' %{http_code}' -H \"x-api-key: \$MODEL_API_KEY\" -d '{}' https://host.openshell.internal:8443/v1/other" | tr -d '\n' | cut -c1-200)"

log ""; log "== (4) what is refused"
log "without the proxy, example.com: $(sb a curl -sS -m 30 -o /dev/null -w '%{http_code}' https://example.com/ | tail -1)"
log "without the proxy, 1.1.1.1:443: $(sb a curl -sS -m 30 -o /dev/null -w '%{http_code}' https://1.1.1.1/ | tail -1)"
for t in "$PRIV:8000" "$HOSTIP:$PORT" "127.0.0.1:3128" "169.254.169.254:80" "host.docker.internal:8443" "localtest.me:80"; do
  log "through the proxy, $t: CONNECT $(sb a sh -c "$P unset NO_PROXY no_proxy; curl -sS -m 30 -p -o /dev/null -w '%{http_connect}' http://$t/" | tail -1)   GET $(sb a sh -c "$P unset NO_PROXY no_proxy; curl -sS -m 30 -o /dev/null -w '%{http_code}' http://$t/" | tail -1)"
done
log "the real token or key in the sandbox's environment or files: $(sb a sh -c 'env; cat /proc/*/environ /sandbox/.* /sandbox/* /tmp/* 2>/dev/null' | tr '\0' '\n' | python3 -I -c 'import os,sys; d=sys.stdin.read(); print(sum(d.count(x) for x in os.environ["SECRETS"].split("\n")))') times"
log ""; log "== OpenShell's log of the sandbox (denials)"; "$OSH" logs a --since 10m --source sandbox 2>/dev/null | grep -iE 'denied|DENY|BLOCK' | cut -c1-260 | tail -12
log "== the forward proxy's refusals"; docker logs lab050-fwd 2>&1 | grep REFUSED | cut -c1-200
