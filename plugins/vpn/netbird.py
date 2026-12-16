"""The vpn plugin's NetBird service (a `"type": "netbird"` entry of .plugins["vpn"].services), host
side. The container gets only a setup key, which can do nothing but enrol a peer into the groups it
was minted for — never the NetBird PAT, which can enumerate and manage every peer. The service's
`auth` must name a netbird-pat: the PAT, which stays here (NB-04), mints a key for this run alone
(single-use, ephemeral, expiring after the service's keyExpiry seconds, joining its groups: NB-03),
handed to the container in a file of its own, /run/credentials/netbird-setup-key (NB-14), and the
exit hook deletes that key and the run's peer (NB-05). A netbird-setup-key (a key you made) is
refused (NB-06): it would enter the container whole, where the agent could reuse it for as long as
it is valid (SEC-09).

A netbird-pat can manage every peer, key and policy of the account, so it never leaves this
process: never in the stage's environment, never on a command line, never passed in. Teardown logs
what fails (and why) rather than failing, and goes on to the peer whatever failed before. As the
PAT's, it runs in the run's process: on the run's end, failure or interrupt (SIGINT, SIGTERM,
SIGHUP), not on a SIGKILL of that process, which leaves the single-use, expiring key and the
ephemeral peer (NB-05; PLG-20's note).
"""
import http.client
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

CLOUD_URL = "https://api.netbird.io"
TIMEOUT = 30  # seconds a NetBird API call may take
TOKEN = re.compile(r"[A-Za-z0-9_.-]+")  # what a NetBird token is made of
CREDENTIAL = "netbird-setup-key"  # the run's key, as /run/credentials/<this> (NB-14)
SERVICE = 'the netbird service of .plugins["vpn"].services'


def check(run, service: dict, name: str, entry: dict) -> dict:
    """The service's settings and its netbird-pat `name` (`entry`), checked before any service is
    started: what start() takes. ValueError naming what is wrong (NB-06, NB-08, NB-09)."""
    if entry.get("type") != "netbird-pat":
        raise ValueError(f"the netbird service's auth '{name}' is a netbird-setup-key: a setup key you made would "
                         "enter the container, where the agent could reuse it (SEC-09). Use a netbird-pat instead: "
                         "the sandbox mints a single-use setup key for each run with it.")
    key = text(entry.get("key"))
    if not key:
        raise ValueError(f"the netbird service's auth '{name}' lacks key.")
    groups = service.get("groups")
    if not isinstance(groups, list) or not groups or not all(isinstance(g, str) and g for g in groups):
        raise ValueError(f"{SERVICE} needs groups: a list of the groups (names or IDs) the run's peer may join, "
                         f"not {json.dumps(groups)}.")
    expiry = service.get("keyExpiry", 600)
    if expiry is None:
        expiry = 600
    if isinstance(expiry, bool) or not isinstance(expiry, int) or not 60 <= expiry <= 86400:
        raise ValueError(f"the keyExpiry of {SERVICE} must be a whole number of seconds from 60 to 86400, "
                         f"not {json.dumps(expiry)}.")
    hostname = service.get("hostname")
    if hostname in (None, ""):
        if not run.env.get("RUN_ID"):
            raise ValueError("RUN_ID: parameter null or not set")
        hostname = f"sandbox-{run.env['RUN_ID']}"
    if not isinstance(hostname, str):
        raise ValueError(f"the hostname of {SERVICE} must be a peer name, not {json.dumps(hostname)}.")
    return {"name": name, "key": key, "managementUrl": text(entry.get("managementUrl")), "groups": groups,
            "expiry": expiry, "peer": hostname}


def start(run, checked: dict) -> None:
    """The run's setup key minted (NB-03), handed to the container in /run/credentials (NB-14), its
    teardown registered (NB-05). ValueError naming what failed (NB-10)."""
    api = Api(checked["managementUrl"], checked["key"], checked["name"])
    peer, expiry = checked["peer"], checked["expiry"]
    key_id, setup_key = mint_setup_key(api, checked["groups"], expiry, peer)
    run.on_exit(lambda: teardown(api, key_id, peer))
    print(f"🔑 NetBird: setup key minted for peer {peer} (single-use, ephemeral, {expiry}s)", flush=True)
    # In a file of its own, never a variable (NB-14). It is single-use: the refresh writes the same key again.
    run.register_credential(CREDENTIAL, 86400, lambda: setup_key)
    # Self-hosted management server; unset means NetBird Cloud.
    if checked["managementUrl"]:
        run.pass_value("NB_MANAGEMENT_URL", checked["managementUrl"])
    run.pass_value("NB_HOSTNAME", peer)


def warn(text: str) -> None:
    print(f"⚠️  vpn: netbird: {text}", file=sys.stderr, flush=True)


def text(value) -> str:
    """A field as jq's `// "" | tostring` gives it: "" for none (null, false), a string as is,
    anything else as JSON."""
    if value is None or value is False:
        return ""
    return value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))


# --- the NetBird API, with the PAT ------------------------------------------------------------------

class ApiError(Exception):
    """A NetBird API call that failed: refused (an HTTP error), unanswered or not JSON."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The PAT goes to the management server alone: a redirect is a failed call, never followed."""

    def redirect_request(self, *args, **kwargs):
        return None


class Api:
    """The NetBird REST API at the management URL (NetBird Cloud's by default), asked with the PAT."""

    def __init__(self, management_url: str, pat: str, auth: str):
        # The PAT goes into an Authorization header: nothing that could end it, or be no token.
        if not TOKEN.fullmatch(pat):
            raise ValueError(f"the netbird-pat '{auth}' holds characters no NetBird token has.")
        self.base = (management_url or CLOUD_URL).rstrip("/") + "/api"
        self._pat = pat
        self.auth = auth
        self._open = urllib.request.build_opener(_NoRedirect).open

    def __call__(self, method: str, path: str, body=None):
        """The response's JSON (None for an empty body); ApiError where the call failed."""
        headers = {"Authorization": f"Token {self._pat}", "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, separators=(",", ":")).encode()
        # Whatever fails, its reason (as curl said it): an HTTP status, an unreachable host, a bad
        # port, a body that broke off. None of them holds a header, so none the PAT.
        try:
            request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
            with self._open(request, timeout=TIMEOUT) as response:
                answer = response.read()
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
            why = str(e).strip() or type(e).__name__
            if isinstance(e, http.client.HTTPException) and type(e).__name__ not in why:
                why = f"{type(e).__name__}: {why}"  # BadStatusLine's is the line alone
            raise ApiError(f"{method} {path}: {why}") from None
        # RecursionError: an answer nested deeper than the parser goes, a failed call like any (NB-05).
        try:
            return json.loads(answer) if answer.strip() else None
        except (ValueError, RecursionError):
            raise ApiError(f"{method} {path}: its answer is not JSON") from None


def mint_setup_key(api: Api, groups: list, expiry: int, name: str) -> tuple:
    """This run's key: (its id, the key), single-use, ephemeral, expiring after `expiry` seconds,
    joining `groups` (names or IDs, check()'s) alone. ValueError naming what is wrong."""
    # The key takes group IDs; the setting takes either, as the dashboard shows them.
    try:
        found = api("GET", "/groups")
        if not isinstance(found, list) or not all(isinstance(g, dict) for g in found):
            raise ApiError("GET /groups: its answer is not a list of groups")
    except ApiError as e:
        raise ValueError(f"could not list the groups at {api.base} (is the netbird-pat '{api.auth}' valid?): {e}") from None
    have = [g.get(k) for g in found for k in ("id", "name")]
    missing = [g for g in groups if g not in have]
    if missing:
        raise ValueError(f"no group {', '.join(missing)} at {api.base}.")
    no_id = [g["name"] for g in found if g.get("name") in groups and g.get("id") in (None, "")]
    if no_id:
        raise ValueError(f"the group {', '.join(no_id)} at {api.base} has no id.")
    ids = sorted({g["id"] for g in found if g.get("id") in groups or g.get("name") in groups}, key=str)
    body = {"name": name, "type": "one-off", "expires_in": expiry, "auto_groups": ids, "usage_limit": 1,
            "ephemeral": True}
    try:
        created = api("POST", "/setup-keys", body)
    except ApiError as e:
        raise ValueError(f"could not create a setup key at {api.base}: {e}") from None
    created = created if isinstance(created, dict) else {}
    key_id, key = text(created.get("id")), text(created.get("key"))
    if not key_id or not key:
        raise ValueError(f"{api.base} created no setup key.")
    return key_id, key


def teardown(api: Api, key_id: str, peer: str) -> None:
    """Once the container is gone, the run's key (spent or not, it enrols nothing more) and the
    run's peer, named `peer`. Never fails, and a failure of one step stops no later one (NB-05): a
    peer it misses is ephemeral anyway."""
    try:
        api("DELETE", f"/setup-keys/{urllib.parse.quote(key_id, safe='')}")
    except ApiError as e:
        warn(f"could not delete setup key {key_id} at {api.base} ({e}); it expires on its own.")
    try:
        peers = api("GET", f"/peers?name={urllib.parse.quote(peer, safe='')}")
        if isinstance(peers, dict):  # out of spec, but the bash took its values as the peers
            peers = list(peers.values())
        if peers is not None and not isinstance(peers, list):
            raise ApiError("GET /peers: its answer is not a list of peers")
    except ApiError as e:
        warn(f"could not list the peers at {api.base} to delete {peer} ({e}); it is ephemeral and goes once offline.")
        return
    ids = [p["id"] for p in peers or [] if isinstance(p, dict) and p.get("name") == peer and "id" in p]
    for found in ids:
        try:
            api("DELETE", f"/peers/{urllib.parse.quote(text(found), safe='')}")
        except ApiError as e:
            warn(f"could not delete peer {peer} ({found}) at {api.base} ({e}); it is ephemeral and goes once offline.")
