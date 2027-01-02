# Security requirements of `src/services/tokens`

What the tokens service shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Tokens

- **SEC-140** The private half of a signing key shall not leave the tokens service, in an export neither, and it shall sign nothing with it but the tokens of AUTH-39.
- **SEC-168** The tokens service shall hand a job no secret but those of the one authentication or login that it mints from.
- **SEC-142** The web UI and the README shall say that whoever has read the tokens service's part of the stack's volume can act as every service account that is let in, until the key is replaced at Google.
- **SEC-48** If a save has `(saved, not shown)` for a secret of which none is kept under that name, then the tokens service shall refuse it, naming the entry and the field.
