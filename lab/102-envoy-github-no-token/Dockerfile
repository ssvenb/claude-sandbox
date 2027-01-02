# G's client: git, gh, git-lfs, socat, curl. Debian packages unpinned (throwaway, like the other stands).
FROM debian:trixie-slim
RUN apt-get update -q && apt-get install -qy --no-install-recommends \
      ca-certificates curl git git-lfs socat gnupg jq iproute2 procps openssh-client >/dev/null \
 && install -d -m 0755 /etc/apt/keyrings \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/gh.gpg \
 && echo "deb [signed-by=/etc/apt/keyrings/gh.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/gh.list \
 && apt-get update -q && apt-get install -qy --no-install-recommends gh >/dev/null \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -m -u 1000 nina
USER 1000
