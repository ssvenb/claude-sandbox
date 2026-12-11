#!/bin/sh
# Build-time install (root, during docker build): the GitHub CLI (gh), which the agent stage logs in
# with the run's token and through which git authenticates (GH-02).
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
ln -sf /opt/plugins/github/bin/gh /usr/local/bin/gh
