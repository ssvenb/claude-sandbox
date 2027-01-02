# G's stand, sourced by run.sh. Client cable (internal isolated) + an outbound network for Envoy's egress to GitHub.
. "$(dirname "$0")/../envoy-gateway/stand.sh"
CL=1 OUT=9; GHIMG=lab-gh-client:1
gh_setup() {  # in the client: map the GitHub hosts to Envoy on the cable, git insteadOf, gh over a unix socket via socat
  local ip=$NET.$CL.2
  in_ cl sh -c "printf '%s gh-envoy\n' $ip | sudo tee -a /etc/hosts >/dev/null" 2>/dev/null || true
  in_ cl sh -c "git config --global url.'http://github.com/'.insteadOf 'https://github.com/'; \
                git config --global url.'http://codeload.github.com/'.insteadOf 'https://codeload.github.com/'; \
                git config --global http.sslverify false"
  # /etc/hosts: real host names -> Envoy (so git's http://github.com reaches Envoy, Host stays github.com)
  for h in github.com api.github.com codeload.github.com objects.githubusercontent.com uploads.github.com lfs.github.com; do
    in_ cl sh -c "echo '$ip $h' | sudo tee -a /etc/hosts >/dev/null"; done
  # gh over a unix socket: socat listens on the socket, forwards to Envoy :80 (plain HTTP)
  docker exec -d "$P-cl" socat UNIX-LISTEN:/tmp/gh.sock,fork,mode=600 TCP:$ip:80
  in_ cl sh -c "mkdir -p ~/.config/gh; printf 'http_unix_socket: /tmp/gh.sock\n' > ~/.config/gh/config.yml"
}
probe_no_token() {
  local t; t=$(cat "$CONF/state/token" 2>/dev/null); [ -z "$t" ] && t="__no_real_token__"
  log "  env of the client's processes: $(cl "cat /proc/1/environ 2>/dev/null | tr '\0' '\n' | grep -i token || true; ps -eo args 2>/dev/null | grep -i token | grep -v grep || true" | head -5 | tr '\n' ';' )"
  log "  the real token appears in env/files/git-config/processes: $(cl "{ cat /proc/*/environ 2>/dev/null | tr '\0' '\n'; git config --global -l 2>/dev/null; cat ~/.config/gh/config.yml ~/.config/gh/hosts.yml 2>/dev/null; ls -R ~ 2>/dev/null; ps -eo args 2>/dev/null; } | grep -F \"$t\" | head -1" | head -1 | sed 's/.\{40\}/&…/' || true; [ -z "$(cl "{ cat /proc/*/environ 2>/dev/null | tr '\0' '\n'; git config --global -l; cat ~/.config/gh/*.yml 2>/dev/null; ps -eo args; } | grep -F \"$t\"")" ] && echo NO || echo YES-LEAK)"
  log "  GH_TOKEN in the client: $(cl 'echo ${GH_TOKEN:-unset}') (a non-secret placeholder); the real token is only in Envoy's file"
}
