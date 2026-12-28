# Security requirements of `src/services/credentials`

What `src/services/credentials` shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Authentications › The authentication file

- **SEC-140** The private half of a signing key (AUTH-37, AUTH-45) shall not leave the credentials service: no op of it shall answer with one, whoever asks, and no plan, job, page, export (CFG-31) and diagnostics line shall hold one; and the credentials service shall sign with it nothing but the tokens of AUTH-39 and of the check of AUTH-46, taking from who asks nothing but an entry's name, never a subject, an audience, a time or a text to sign.
- **SEC-141** The credentials service shall sign a token for the stack's executor alone (the identity `executor`), which shall hand it on in three ways and no other: in the plan of a run that names the entry to mint with (USR-12), to a service that asks for that entry (USR-04), and to the check that the user has started (AUTH-44, AUTH-46); so that a run's host side (its executor's container and the containers of its plugins' processes, SEC-117) holds the signed tokens of the entries that the run mints with and of no others, and the run's own container, the agent's, one beside it and a driver's hold none.

## Authentications › Authentication types

- **SEC-48** When the web UI's menu General saves an entry whose secret field is `(saved, not shown)`, the credentials service shall keep the value saved under that entry's name, and if none is saved under it, then refuse the save with an error message naming the entry and the field.

## Services › The credentials service

- **CRED-15** The credentials service shall never answer a request with a token it reuses (CRED-12) from another configuration: not a run with another run's token or with a configuration without a role's, nor a configuration without a role with a run's.
