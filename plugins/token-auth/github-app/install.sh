#!/bin/sh
# Build-time install (root, during docker build), github-app kind (run by ../install.sh). GitHub
# CLI (gh), used to authenticate git and drive GitHub workflows.
set -eu

curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
    | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg
chmod go+r /usr/share/keyrings/githubcli-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
    > /etc/apt/sources.list.d/github-cli.list
apt-get update
apt-get install -y --no-install-recommends gh
rm -rf /var/lib/apt/lists/*

# Ahead of /usr/bin/gh on PATH: picks the token for the repo gh acts on (bin/gh). COPY'd later.
ln -sf /opt/plugins/token-auth/github-app/bin/gh /usr/local/bin/gh
