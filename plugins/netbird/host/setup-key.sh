# shellcheck shell=bash
# The NetBird side of the host stage, sourced by netbird's host.sh (bash, on YOUR machine): the
# authentication NB_AUTH names, and — for a netbird-pat — the setup key minted with it for one run,
# and its teardown.
#
# A netbird-pat can manage every peer, key and policy of the account, so it never leaves this
# shell: not exported (stage.sh hands the run only what is), never on a command line (curl reads
# the header from stdin), never passed in. What enters the container is a key minted for this run
# alone: single-use, ephemeral (its peer goes once offline), expiring after NB_KEY_EXPIRY seconds,
# and joining only the configured groups. When the run ends, netbird_teardown deletes the key and
# the run's peer; it logs what fails rather than failing the teardown.

NETBIRD_CLOUD_URL=https://api.netbird.io

netbird_warn() { echo "⚠️  netbird: $*" >&2; }

# netbird_read_auth: the entry NB_AUTH names, from $SANDBOX_AUTH_FILE — this setting fills no
# variables (it takes two types), so the plugin reads the entry itself. Sets NB_AUTH_TYPE and the
# unexported _nb_key, _nb_management_url.
netbird_read_auth() {
  local file=${SANDBOX_AUTH_FILE:-$HOME/.config/claude-sandbox/auth.json} entry mode
  [ -r "$file" ] || die "netbird: NB_AUTH=$NB_AUTH, but there are no authentications at '$file'."
  mode=$(stat -c %a "$file" 2>/dev/null || stat -f %Lp "$file")
  (( (8#$mode & 8#077) == 0 )) \
    || die "netbird: authentications '$file' hold keys and tokens: make the file readable by you alone (chmod 600 $file)."
  entry=$(jq -c --arg n "$NB_AUTH" '.[$n] // empty' "$file") \
    || die "netbird: authentications '$file' are not valid JSON."
  [ -n "$entry" ] || die "netbird: no authentication '$NB_AUTH' in $file."
  NB_AUTH_TYPE=$(jq -r '.type // ""' <<<"$entry")
  case "$NB_AUTH_TYPE" in
    netbird-pat|netbird-setup-key) ;;
    *) die "netbird: authentication '$NB_AUTH' in $file is a ${NB_AUTH_TYPE:-entry without a type}, not a netbird-pat or a netbird-setup-key." ;;
  esac
  _nb_key=$(jq -r '.key // "" | tostring' <<<"$entry")
  [ -n "$_nb_key" ] || die "netbird: authentication '$NB_AUTH' in $file lacks key."
  _nb_management_url=$(jq -r '.managementUrl // "" | tostring' <<<"$entry")
}

# netbird_api METHOD PATH [JSON]: the response body of a NetBird REST API call made with the PAT,
# failing on an HTTP error. The token goes to curl on stdin, as a config line.
netbird_api() {
  local method=$1 path=$2 body=${3:-}
  local args=(--silent --show-error --fail --max-time 30 --config - -X "$method"
              -H 'Accept: application/json' "${_nb_api:?}$path")
  [ -z "$body" ] || args+=(-H 'Content-Type: application/json' --data-binary "$body")
  printf 'header = "Authorization: Token %s"\n' "$_nb_pat" | curl "${args[@]}"
}

# netbird_mint_setup_key GROUPS_JSON EXPIRY NAME: mints this run's key with the PAT in _nb_key;
# sets NB_SETUP_KEY_ID and the unexported _nb_setup_key.
netbird_mint_setup_key() {
  local groups=$1 expiry=$2 name=$3 all missing ids body created
  _nb_pat=$_nb_key
  # It goes into a curl config line between quotes: nothing that could end them.
  [[ $_nb_pat =~ ^[A-Za-z0-9_.-]+$ ]] || die "netbird: the netbird-pat '$NB_AUTH' holds characters no NetBird token has."
  _nb_api="${_nb_management_url:-$NETBIRD_CLOUD_URL}"
  _nb_api="${_nb_api%/}/api"

  [[ $expiry =~ ^[0-9]+$ ]] && [ "$expiry" -ge 60 ] && [ "$expiry" -le 86400 ] \
    || die "netbird: NB_KEY_EXPIRY must be 60 to 86400 seconds, not '$expiry'."
  jq -e 'type == "array" and length > 0 and all(type == "string" and . != "")' <<<"$groups" >/dev/null 2>&1 \
    || die "netbird: a netbird-pat needs .plugins[\"netbird\"].groups: the groups (names or IDs) the run's peer may join."

  # The key takes group IDs; the setting takes either, as the dashboard shows them.
  all=$(netbird_api GET /groups) || die "netbird: could not list the groups at $_nb_api (is the netbird-pat '$NB_AUTH' valid?)."
  missing=$(jq -r --argjson want "$groups" '[.[] | .id, .name] as $have | $want - $have | join(", ")' <<<"$all")
  [ -z "$missing" ] || die "netbird: no group $missing at $_nb_api."
  ids=$(jq -c --argjson want "$groups" '[.[] | select(.id as $i | .name as $n | any($want[]; . == $i or . == $n)) | .id] | unique' <<<"$all")

  body=$(jq -nc --arg name "$name" --argjson expiry "$expiry" --argjson groups "$ids" \
    '{name: $name, type: "one-off", expires_in: $expiry, auto_groups: $groups, usage_limit: 1, ephemeral: true}')
  created=$(netbird_api POST /setup-keys "$body") || die "netbird: could not create a setup key at $_nb_api."
  NB_SETUP_KEY_ID=$(jq -r '.id // ""' <<<"$created")
  _nb_setup_key=$(jq -r '.key // ""' <<<"$created")
  [ -n "$NB_SETUP_KEY_ID" ] && [ -n "$_nb_setup_key" ] || die "netbird: $_nb_api created no setup key."
}

# netbird_teardown: once the container is gone, the run's key (spent or not, it enrols nothing
# more) and the run's peer, named NB_PEER_NAME. Never fails: a peer it misses is ephemeral anyway.
netbird_teardown() {
  local peers id
  netbird_api DELETE "/setup-keys/$NB_SETUP_KEY_ID" >/dev/null \
    || netbird_warn "could not delete setup key $NB_SETUP_KEY_ID at $_nb_api; it expires on its own."
  if peers=$(netbird_api GET "/peers?name=$(jq -rn --arg n "$NB_PEER_NAME" '$n | @uri')"); then
    for id in $(jq -r --arg n "$NB_PEER_NAME" '.[]? | select(.name == $n) | .id' <<<"$peers" 2>/dev/null); do
      netbird_api DELETE "/peers/$id" >/dev/null \
        || netbird_warn "could not delete peer $NB_PEER_NAME ($id) at $_nb_api; it is ephemeral and goes once offline."
    done
  else
    netbird_warn "could not list the peers at $_nb_api to delete $NB_PEER_NAME; it is ephemeral and goes once offline."
  fi
  return 0
}
