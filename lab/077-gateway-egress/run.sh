#!/bin/bash
# 077 / ASM-117: egress through agentgateway, against the real GitHub and npm. Needs GITHUB_TOKEN_FILE (a token that may push to REPO), REPO and BRANCH, a branch of
# your own. PUSH=1 pushes BRANCH as it is here and, with PR_ARGS="--title … --body-file /ca/body.md --base …" and PR_BODY=<file>, opens a pull request: by session a, through the gateway.
N=77; . "$(dirname "$0")/../agentgateway/stand.sh"
REPO=${REPO:-ssvenb/claude-sandbox}; BRANCH=${BRANCH:-$(git -C "$HERE" branch --show-current)}; TF=${GITHUB_TOKEN_FILE:-/run/credentials/github-token}
head1 "077 egress"
token() { printf '%s' "$2" > "$WORK/c/.t"; chmod 644 "$WORK/c/.t"; mv "$WORK/c/.t" "$WORK/c/$1.token"; printf 'x-access-token:%s' "$2" | base64 -w0 > "$WORK/c/.t"; chmod 644 "$WORK/c/.t"; mv "$WORK/c/.t" "$WORK/c/$1.basic"; }
ca; token a "$(cat "$TF")"; token b "$(cat "$TF")"
net a 1; net b 2; net out 9 ""
CFG=$(mktemp); sed "s#@REPO@#$REPO#g" "$HERE/config.yaml" > "$CFG"; ( HERE=$WORK; cp "$CFG" "$WORK/config.yaml"; gateway a:1 b:2 out ); rm "$CFG"
PX="-e HTTPS_PROXY=http://gateway:3000 -e GH_TOKEN=placeholder"; session a 1 "$PX"; session b 2 "$PX"
say() { local w=$1; shift; local o; o=$("$@" 2>&1); local r=$?; log "$w: exit $r | $(echo "$o" | grep -v '^$' | tail -${LINES_:-2} | tr '\n' '|' | cut -c1-330)"; }
issuer() { in_ a sh -c "echo | openssl s_client -proxy gateway:3000 -connect $1:443 -servername $1 2>/dev/null | openssl x509 -noout -issuer"; }
head2 "whose certificate a session sees"
for h in github.com api.github.com registry.npmjs.org api.anthropic.com example.com; do log "$h: $(issuer $h)"; done
head2 "no token in the container"; log "a: $(in_ a env | grep -iE 'token' )"
head2 "git and gh, a (may write) and b (may read)"
U=https://github.com/$REPO.git
for s in a b; do
  say "$s git ls-remote" in_ $s git ls-remote "$U" "refs/heads/$BRANCH" refs/heads/main
  LINES_=1 say "$s gh pr list" in_ $s gh pr list -R "$REPO" -L 1 --json number
  LINES_=1 say "$s gh api, one pull request" in_ $s gh api "repos/$REPO/pulls?per_page=1" --jq length
done
say "b git push, dry run" in_ b sh -c "cd /tmp && git init -q p 2>/dev/null; cd p && git -c user.name=x -c user.email=x@x commit -q --allow-empty -m x; git push --dry-run $U HEAD:refs/heads/$BRANCH"
say "b gh pr create" in_ b gh pr create -R "$REPO" --head "$BRANCH" --base main --title x --body x
say "b REST: POST pulls" in_ b gh api -X POST "repos/$REPO/pulls" -f title=x
say "b GraphQL mutation, escaped as \\u006d" in_ b curl -s -w ' %{http_code}' https://api.github.com/graphql -d '{"query":"\u006dutation{addStar(input:{starrableId:\"x\"}){clientMutationId}}"}'
say "b git-receive-pack by POST" in_ b curl -s -o /dev/null -w '%{http_code}' -X POST "https://github.com/$REPO.git/git-receive-pack"
say "b another x-caller by its own header" in_ b curl -s -w ' %{http_code}' -H "x-caller: $NET.1.10" -X POST "https://github.com/$REPO.git/git-receive-pack"
say "a another repository" in_ a git ls-remote https://github.com/agentgateway/agentgateway.git HEAD
say "a git push, dry run" in_ a sh -c "cd /tmp && git clone -q --depth 1 $U r && cd r && git -c user.name=x -c user.email=x@x commit -q --allow-empty -m x && git push --dry-run origin HEAD:refs/heads/$BRANCH"
if [ -n "${PUSH:-}" ]; then
  git -C "$HERE" bundle create -q "$WORK/b.bundle" "$BRANCH"; docker cp -q "$WORK/b.bundle" "$P-a:/tmp/b.bundle"; [ -z "${PR_BODY:-}" ] || cp "$PR_BODY" "$WORK/pub/body.md"
  LINES_=3 say "a git push, for real" in_ a sh -c "git clone -q -b $BRANCH /tmp/b.bundle /tmp/w && cd /tmp/w && git push $U HEAD:refs/heads/$BRANCH"
  [ -n "${PR_ARGS:-}" ] && say "a gh pr create, for real" in_ a sh -c "gh pr create -R $REPO --draft --head $BRANCH $PR_ARGS"
fi
head2 "GraphQL and other repositories"
cat > "$WORK/pub/gql.sh" <<'P'
# gql.sh: what each query got, by its HTTP status and the first of the answer
q() { printf '  %s: ' "$1"; curl -s -w ' %{http_code}\n' https://api.github.com/graphql -d "$2" | tr '\n' ' ' | cut -c1-150 | tr -d '\n'; echo; }
q "another repository by variables" '{"query":"query($o:String!,$n:String!){repository(owner:$o,name:$n){name}}","variables":{"o":"agentgateway","n":"agentgateway"}}'
q "another repository written into the query" '{"query":"{repository(owner:\"agentgateway\",name:\"agentgateway\"){name}}"}'
q "its own, and from there to others of the owner" "{\"query\":\"query(\$owner:String!,\$repo:String!){repository(owner:\$owner,name:\$repo){owner{repositories(first:2,privacy:PUBLIC){nodes{name}}}}}\",\"variables\":{\"owner\":\"$1\",\"repo\":\"$2\"}}"
q "a mutation on another repository (an ID that does not exist)" '{"query":"mutation{addComment(input:{subjectId:\"PR_not_there\",body:\"x\"}){clientMutationId}}"}'
printf '  gh pr list: '; gh pr list -R "$1/$2" -L 1 --json number 2>&1 | tail -1 | cut -c1-150
P
chmod 644 "$WORK/pub/gql.sh"; gql() { in_ $1 sh /ca/gql.sh "${REPO%/*}" "${REPO#*/}"; }
log "a, config.yaml"; gql a; log "b, config.yaml"; gql b
log "REST, by path: a opens a pull request here without saying of what: $(in_ a curl -s -o /dev/null -w '%{http_code}' -X POST https://api.github.com/repos/$REPO/pulls -d "{}") (422 is GitHub's own); in another repository: $(in_ a curl -s -w ' %{http_code}' -X POST https://api.github.com/repos/agentgateway/agentgateway/pulls -d "{}")"
log "both, with a rule on the body more: no text written into the query, and its variables name this repository"
BODY='json(request.body).with(q, !q.query.contains("\\"") \&\& q.variables.owner == "'${REPO%/*}'" \&\& (has(q.variables.repo) ? q.variables.repo : q.variables.name) == "'${REPO#*/}'")'
sed "s#@NET@#$NET#g; s#@REPO@#$REPO#g" "$HERE/config.yaml" | sed "s#authorization: {rules: \[{allow: 'request.path == \"/graphql\"#authorization: {rules: [{allow: 'request.path == \"/graphql\" \&\& $BODY#; s#\&\& !json(request.body).query.contains(\"mutation\")#\&\& !json(request.body).query.contains(\"mutation\") \&\& $BODY#" > "$WORK/body.yaml"
config "$WORK/body.yaml"; sleep 1.5; log "rules with it in the file: $(grep -c 'q.variables.owner' "$WORK/c/config.yaml"); load errors since: $(docker logs --since 2s "$P-gw" 2>&1 | grep -c 'Failed to reload')"; log a; gql a; log b; gql b
sed "s#@REPO@#$REPO#g" "$HERE/config.yaml" > "$WORK/body.yaml"; config "$WORK/body.yaml"; sleep 1.5
head2 "a replaced token file, without a restart"
code() { in_ a curl -s -o /dev/null -w '%{http_code}' "https://api.github.com/repos/$REPO/pulls?per_page=1"; }
until_() { local t0; t0=$(now); for _ in $(seq 300); do [ "$(code)" = "$1" ] && { log "$2: $1 after $(( $(now) - t0 )) ms"; return; }; sleep .1; done; log "$2: not within $(( $(now) - t0 )) ms"; }
log "before: $(code)"; token a "ghs_made_up"; until_ 401 "a's token replaced by a made-up one"; log "b meanwhile: $(in_ b curl -s -o /dev/null -w '%{http_code}' "https://api.github.com/repos/$REPO/pulls?per_page=1")"; token a "$(cat "$TF")"; until_ 200 "the good one again"
head2 "npm, and Claude Code to the real API"
( LINES_=1 say "a npm install (express)" in_ a sh -c 'mkdir -p /tmp/n && cd /tmp/n && npm install --no-fund --no-audit express@5' ) &
( LINES_=1 say "a Claude Code with a made-up token (the API's own refusal is the answer wanted)" in_ a sh -c 'cd /tmp && CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-made-up timeout 50 claude -p hi --output-format json </dev/null | grep -oE "\"(result|is_error|api_error_status)\":(\"[^\"]*\"|[^,]*)" | paste -sd" "' ) & wait $(jobs -p | tail -2)
head2 "the gateway's log: requests by route, method, status"; docker logs "$P-gw" 2>&1 | grep -oE 'route=[^ ]*.*' | sed -E 's/.*route=([^ ]*)/\1 &/' | awk '{r=$1; m="";st="";for(i=2;i<=NF;i++){if($i~/^http.method=/)m=$i; if($i~/^http.status=/)st=$i} print r,m,st}' | sort | uniq -c | sort -rn | head -14
