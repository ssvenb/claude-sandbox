# Requirements of `src/services/credentials`

What `src/services/credentials` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Authentications

### The authentication file

- **AUTH-01** The sandbox shall take the authentications, the identities a sandbox may act as (a GitHub App, a Google Cloud service account, …), each under a name, from the authentication file `auth.json`, which the credentials service keeps through the storage port, configured once per machine outside every project.

```json
{
  "coder":    {"type": "github-app", "appId": "123456"},
  "reviewer": {"type": "github-app", "appId": "234567"},
  "data":     {"type": "gcp-service-account", "serviceAccount": "sandbox@my-project.iam.gserviceaccount.com"},
  "openai":   {"type": "api-key", "key": "sk-…"}
}
```

- **AUTH-03** The sandbox shall take a field whose name ends in `File` (a private key, a credential configuration) from a file of its own that the credentials service keeps for that entry and field, never from a value in the entry.
- **AUTH-20** When a `File` field's file is uploaded in the web UI's menu General and AUTH-43 does not have it refused, the credentials service shall keep it for its entry and field (AUTH-03), in place of the one before.
- **AUTH-04** Where an `auth` setting's `fills` names an optional `File` field, the sandbox shall set that variable to the file's path (AUTH-03) where the file is in place, or to the path of the credential that USR-12 has in its place, and leave it unset where there is neither (a gcp-service-account's `credentialFile`).
- **AUTH-25** Where an `auth` setting's `fills` names a required `File` field, the sandbox shall set that variable to the file's path (AUTH-03) whether the file is in place or not, so that the stage that needs it says where it belongs.
- **AUTH-06** The authentication file shall be the only place a key, a token or an identity is configured; no plugin or agent shall have a setting holding one, and a project shall only name an entry.
- **AUTH-28** If what is to be saved or imported as the authentication file is not a JSON object of entries keyed by name, each an object, then the sandbox shall refuse it with an error message saying so and leave the authentication file as it is.
- **AUTH-09** The sandbox shall pass nothing of the authentication file to the container but what a plugin hands over.
- **AUTH-37** The credentials service shall keep through the storage port, made as it starts where there is none, the sandbox's **signing key**, an RSA key pair of 2048 bits, and its **issuer**, `https://<32 hexadecimal digits>.claude-sandbox.invalid`, the digits drawn at random once and never changed after: an address that nothing serves and that nobody can register.
- **AUTH-38** When the user saves in the web UI's menu General the name of the provider that they have registered with Google for the sandbox, the credentials service shall keep it, and from then on each entry of the type `gcp-service-account` whose `credentialFile` is not in place shall be **on the sandbox's own identity**; if the name is not of the form `projects/<number>/locations/global/workloadIdentityPools/<pool>/providers/<provider>` (it has the project's ID in place of its number, say), then the credentials service shall refuse it, naming the part that is wrong, and keep what it had.
- **AUTH-39** When the stack's executor asks for an entry on the sandbox's own identity (USR-04, USR-12), the credentials service shall answer it with a token signed for that entry, a JSON Web Token signed by `RS256` with the signing key and naming that key, that has the issuer of AUTH-37, the registered provider as its audience (AUTH-38), the entry's own subject (AUTH-40), a time of issue 60 s before it was signed and an end 1 h after; and while a service has the entry watched (USR-05), it shall sign another every 30 min.
- **AUTH-40** The subject of an entry in a signed token (AUTH-39) shall be the entry's name and that of no other entry; if the name is not 1 to 127 letters, digits, `.`, `_` and `-`, then the credentials service shall sign nothing for the entry, and the web UI's menu General shall say beside it that it needs another name, or a credential file of its own.
- **AUTH-43** If the file that is uploaded or imported as the `credentialFile` of a `gcp-service-account` is not a Google credential that needs nothing of the host, that is, a JSON object whose `type` is `service_account` or `authorized_user`, or `external_account` with a `credential_source` that names a `url` and nothing else to take the token from, not one on the host's loopback (USR-15), then the credentials service shall refuse it, naming what it rests on (its type, or the file, the certificate, the program or the address that it names) and saying that the sandbox's own identity needs no file, and keep what it had.
- **AUTH-44** When the user starts in the web UI's menu General the check of a `gcp-service-account` entry, the sandbox shall ask Google for an access token for the entry's service account with the credential that a run naming the entry would have, and shall show within 60 s that Google gave one, or at which step it ended (the exchange of the signed token, the uploaded credential's own token, the service account's token), with the HTTP status and the error and its description word for word as Google gave them, or that Google did not answer, and why; it shall show nothing of a token and keep none.
- **AUTH-45** When the user asks in the web UI's menu General for a new signing key, the credentials service shall make a second one, in place of a second one there was, and go on signing with the first; until the change of AUTH-46 the menu General shall show two key sets with the command for each, the one with both public halves, for a change without a break, and the one with the new half alone, for a key that somebody may have read, saying that Google takes nothing signed with the first key from the moment it has the latter.
- **AUTH-46** When the user has the sandbox go over to the second signing key (AUTH-45), naming an entry on the sandbox's own identity, the sandbox shall first make the check of AUTH-44 for that entry with a token signed with the second key; where Google gives an access token, the credentials service shall remove the first key, sign with the second alone from then on, sign anew at once for each entry that is watched (AUTH-39), and the menu General shall say that the key set at Google is now to be replaced by the one with the new half alone; where Google does not, it shall keep both keys, go on signing with the first, and show what Google said.
- **AUTH-10** The sandbox shall mint GitHub and Google tokens on the host.

## Services

### The credentials service

The credentials service hands a run's container its short-lived credentials (SEC-10) as files in
`/run/credentials`, mounted read-only. A plugin or the agent puts and removes one at any time, or
declares a timed one that the service mints and refreshes; the service also answers the token
interface (PLG-33), running each provider as a job. The rules of name, mode and atomic replacement
are the service's alone.

- **CRED-01** When a run opens on the credentials service, the credentials service shall make the run's credentials, a secret of the runtime port (RTM-14), which the driver interface has mounted read-only at `/run/credentials` in the run's container (SVC-40).
- **CRED-02** When a run's plugin or agent puts a credential (`run.put_credential(name, data)`), the credentials service shall put `data` as `name` among the run's credentials (RTM-14), which the container finds as the file `/run/credentials/<name>`, readable by its user alone, as it shall put each timed credential it mints (CRED-06), replacing one of that name in one step, and answer only once it is in place.
- **CRED-03** When a run's plugin or agent removes a credential (`run.remove_credential(name)`), the credentials service shall remove `name` from the run's credentials; where there is none, it shall change nothing and answer as for a removal.
- **CRED-04** If a credential's name is not 1 to 64 letters, digits, `_`, `.` and `-`, or starts with `.` or `-`, or its data is not text of at most 64 KiB, then the credentials service shall refuse the request with the kind `bad_request`, naming which.
- **CRED-05** If a run's plugin or agent puts or removes a credential that another plugin or the agent of the run put or declared (CRED-06), then the credentials service shall refuse the request with the kind `conflict`, naming the plugin or agent it belongs to.
- **CRED-06** Where a plugin or an agent declares a timed credential in its `register(api)` (`api.credential(name, interval, mint, timeout)`), the credentials service shall mint it for each run the plugin or agent runs in, first once every host stage of the run is done and before its image is built, a mint that fails or gives nothing stopping the run with what it wrote to its standard error, and then every `interval` seconds in the background while the run lasts, by the wall clock, so that a suspended host mints as soon as it wakes, a new credential replacing the one before in one step, and one that fails leaving it and being tried again a minute later; each mint a job of its own (SVC-41) as `plugin:<name>@<run>` or `agent:<name>@<run>`, handed a `run` of the run (its configuration, its environment and `token`).
- **CRED-07** If a timed credential's `interval` is not a whole number of seconds from 60 to 86400, its `timeout` is not one from 1 to 120 (default 30), or its name breaks CRED-04, then the plugin's or agent's `register(api)` shall raise an exception naming the plugin or agent and the credential (PLG-16).
- **CRED-08** If two of a run's plugins, or a plugin and the agent, declare a timed credential of the same name, then the run shall stop with an error message naming both and the credential, before any host stage runs.
- **CRED-09** If a mint runs longer than its `timeout`, then the credentials service shall kill it (SVC-42) and take it as failed: a first mint or a refresh, as CRED-06 says of each.
- **CRED-10** When a run closes, the credentials service shall stop the run's mints and remove the run's credentials.
- **CRED-11** When a caller asks the credentials service for a token (`token(type, which)`: a run's plugin or agent for its run, a polling job for a project's configuration without a role), the credentials service shall answer it from a provider enabled in that configuration (PLG-34), running the provider's mint as a job of its own (SVC-41) as `plugin:<provider>@<run>` or `plugin:<provider>`, killed after 30 s, unless CRED-12 reuses a token.
- **CRED-12** Where a provider's answer gives a reuse time (at most 3300 s), the credentials service shall answer each later request of the same type and `which` in the same configuration with that token until the reuse time is up, keeping it in its memory alone.
- **CRED-13** The credentials service shall learn which plugins of a configuration provide tokens, and which timed credentials a run's plugins and agent declare, from the driver interface (its `open_run` for a run, its catalog job for a project's configuration without a role), reading no manifest and importing no `plugin.py` itself.
