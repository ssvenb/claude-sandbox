# G's stand, sourced by run.sh. Client cable (internal isolated) + an outbound network for Envoy's egress to GitHub.
. "$(dirname "$0")/../envoy-gateway/stand.sh"
CL=1 OUT=9; GHIMG=lab-gh-client:1
probe_no_token() {
  # Collect the container's whole state, then check on the HOST (so the check's own command is never in the container's
  # process list) whether the real token value appears anywhere.
  local sources t
  sources=$(cl 'cat /proc/*/environ 2>/dev/null | tr "\0" "\n"; git config --global -l 2>/dev/null; cat ~/.config/gh/*.yml 2>/dev/null; ls -aR ~ 2>/dev/null; cat ~/.git-credentials 2>/dev/null; ps -eo args 2>/dev/null')
  t=$(cat "$CONF/state/token" 2>/dev/null)
  log "  GH_TOKEN in the client = $(cl 'printf %s \"${GH_TOKEN:-unset}\"') (a non-secret placeholder); git config has no token: $(cl 'git config --global -l 2>/dev/null | grep -ci token')"
  if [ -n "$t" ] && printf '%s' "$sources" | grep -qF "$t"; then
    log "  LEAK: the real token is in the container (env/file/git-config/process)"
  else
    log "  the real token appears NOWHERE in the container: env, files, git config, gh config, ~/.git-credentials, process args — it lives only in Envoy's file"
  fi
}
