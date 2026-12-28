**Feasibility:** no assumptions

# Local tries, 2026-12-27

Run in the research container, with no Google account. They show what the programs do on this side; none shows that Google accepts
anything, and none settles an assumption.

## gcloud's sign-in without a terminal or a browser

Google Cloud CLI 596.0.2, unpacked (524 MB), an empty `CLOUDSDK_CONFIG`, standard input a pipe held open and never written to:

| Command | Result |
|---|---|
| `gcloud auth application-default login --no-launch-browser` | prints a link to `accounts.google.com` (redirect `https://sdk.cloud.google.com/applicationdefaultauthcode.html`, scopes `openid`, `userinfo.email`, `cloud-platform`, `sqlservice.login`), then `Once finished, enter the verification code provided in your browser:` and waits; `EOFError` once the pipe closed |
| the same with `--login-config` of a made-up workforce pool | the same with a link to `auth.cloud.google/authorize` |
| the same with `--impersonate-service-account` | the same, with the scope `cloud-platform` alone |

Nobody signed in, so what follows the code is not shown.

## google-auth 2.62.2, the version in `uv.lock`

| Tried | Result |
|---|---|
| a token signed with a fresh RSA key by PyJWT, given to `identity_pool.Credentials`, against a local stand-in for STS and IAM that checks the signature by the public JWK | both calls made in order, a service account's token came back |
| an `external_account` file with `credential_source.file` as `GOOGLE_APPLICATION_CREDENTIALS`, then `google.auth.default` and `impersonated_credentials`, as `mint.py` does | the exchange, then the impersonation with the federated token |
| `identity_pool.Credentials.from_file`, as `mint.py` and `broker.py` load a `credentialFile`, on a `service_account`, an `authorized_user` and an `external_account_authorized_user` file | refused each time: `A valid credential source or a subject token supplier must be provided` |
| `google.auth.load_credentials_from_dict`, as `proxy.py` loads it, on the same three | loaded each time |
