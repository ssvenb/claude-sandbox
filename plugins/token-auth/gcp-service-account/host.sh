# shellcheck shell=bash
# Host stage, gcp-service-account kind (sourced by ../host.sh). Your Google login (application default credentials) stays on this machine: it mints 1-hour tokens for the service
# account, and the container only ever sees the current one, as /run/credentials/gcp-token. What
# the agent can do is exactly what that service account's IAM roles allow — scope it accordingly.

[[ $GCP_SERVICE_ACCOUNT =~ ^[^@[:space:]]+@[^@[:space:]]+\.gserviceaccount\.com$ ]] \
  || die "token-auth: the serviceAccount of authentication '${GCP_AUTH:-}' must be a service account email (…@….iam.gserviceaccount.com), got '$GCP_SERVICE_ACCOUNT'."

# A user-managed service account's email names its project; anything else needs the entry's project.
GCP_AUTH_PROJECT=${GCP_PROJECT:-}
if [ -z "$GCP_AUTH_PROJECT" ] && [[ $GCP_SERVICE_ACCOUNT =~ @([a-z0-9-]+)\.iam\.gserviceaccount\.com$ ]]; then
  GCP_AUTH_PROJECT=${BASH_REMATCH[1]}
fi
[ -n "$GCP_AUTH_PROJECT" ] || die "token-auth: cannot tell the project from '$GCP_SERVICE_ACCOUNT'; give authentication '${GCP_AUTH:-}' a project."

# Workload identity federation: the host's own credential (e.g. an X.509 cert) instead of a login.
GCP_CREDENTIAL_FILE=${GCP_CREDENTIAL_FILE:-}
[ -z "$GCP_CREDENTIAL_FILE" ] || [ -r "$GCP_CREDENTIAL_FILE" ] \
  || die "token-auth: the credentialFile of authentication '${GCP_AUTH:-}' is not readable: upload it in the sandbox settings again."

GCP_AUTH_DIR=$TOKEN_AUTH_DIR/gcp-service-account
gcp_auth_mint() {
  GCP_SERVICE_ACCOUNT="$GCP_SERVICE_ACCOUNT" GCP_CREDENTIAL_FILE="$GCP_CREDENTIAL_FILE" \
    "$GCP_AUTH_DIR/mint.py"
}
# Tokens live 1h; 40 min leaves room for failed attempts, and every token the container's metadata
# server hands out has at least 20 min left.
register_credential gcp-token 2400 gcp_auth_mint

pass_value GCP_SERVICE_ACCOUNT "$GCP_SERVICE_ACCOUNT"
pass_value GCP_PROJECT "$GCP_AUTH_PROJECT"
echo "☁️  token-auth: $GCP_SERVICE_ACCOUNT (project $GCP_AUTH_PROJECT)${GCP_CREDENTIAL_FILE:+ via $GCP_CREDENTIAL_FILE}"
