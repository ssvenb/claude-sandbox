# ASM-21: one image with every program the host-side services need (research/docker-stack/findings/06-host-programs.md).
# Build context (run.sh makes it): checkout/ = `git archive` of the repository at the commit under test.
# Debian trixie: its python3 is 3.13, the version CI and the agent image use (pyproject: requires-python >=3.9).
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 git jq openssl openssh-client openconnect hostname ca-certificates curl xz-utils \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /uvx /usr/local/bin/

# oauth2-proxy, pinned and checked against the release's own sha256 file (as SEC-78 does for Node).
ARG OAUTH2_PROXY_VERSION=v7.15.6
ARG OAUTH2_PROXY_SHA256=91b3e86d9c2de679a516e6696704e3fd1acf67e8b8f7be77b618f086f72fb1f0
RUN f=oauth2-proxy-${OAUTH2_PROXY_VERSION}.linux-amd64 \
    && curl -fsSL -o /tmp/o.tgz https://github.com/oauth2-proxy/oauth2-proxy/releases/download/${OAUTH2_PROXY_VERSION}/$f.tar.gz \
    && echo "${OAUTH2_PROXY_SHA256}  /tmp/o.tgz" | sha256sum -c - \
    && tar -xzf /tmp/o.tgz -C /tmp && install -m 755 /tmp/$f/oauth2-proxy /usr/local/bin/oauth2-proxy && rm -rf /tmp/o.tgz /tmp/$f

# Node, pinned, checked against nodejs.org's SHASUMS256.txt value (SEC-78's check, at build time).
ARG NODE_VERSION=v22.24.0
ARG NODE_SHA256=041b90ba23e6cdf953295aa9eb437e4eba1e161eb492d52b63c1860ae428a463
RUN curl -fsSL -o /tmp/node.tgz https://nodejs.org/dist/${NODE_VERSION}/node-${NODE_VERSION}-linux-x64.tar.gz \
    && echo "${NODE_SHA256}  /tmp/node.tgz" | sha256sum -c - \
    && mkdir -p /opt/node && tar -xzf /tmp/node.tgz --strip-components=1 -C /opt/node && rm /tmp/node.tgz
ENV PATH=/opt/node/bin:$PATH

# The claude CLI (the dashboard's sign-in, WEB-72), pinned.
ARG CLAUDE_CODE_VERSION=2.1.353
RUN npm install -g --no-audit --no-fund @anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}

# The locked Python environment at a container-only path (ASM-22), from pyproject.toml and uv.lock alone.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON=/usr/bin/python3 UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
COPY checkout/pyproject.toml checkout/uv.lock /opt/lock/
RUN cd /opt/lock && uv sync --frozen --no-dev --no-install-project

# The web UI's build (drivers/web/setup.sh: npm ci && npm run build in web/), kept in the image.
COPY checkout/ /opt/web-build/
RUN cd /opt/web-build/web && npm ci --no-audit --no-fund && npm run build \
    && mkdir -p /opt/web-dist && cp -a dist/. /opt/web-dist/ && cd / && rm -rf /opt/web-build

# The image is per user (claude-sandbox-host:NAME): its /etc/passwd and /etc/group name the user's uid and
# gid (ASM-03; ssh refuses to start without it: "No user exists for uid"). No home is made: $HOME is mounted.
ARG USER_NAME=node
ARG USER_UID=999
ARG USER_GID=1000
ARG USER_HOME=/home/node
RUN echo "${USER_NAME}:x:${USER_GID}:" >> /etc/group \
    && echo "${USER_NAME}:x:${USER_UID}:${USER_GID}::${USER_HOME}:/bin/sh" >> /etc/passwd

# /usr/sbin too: Debian's openconnect is /usr/sbin/openconnect, and plugins/vpn/anyconnect.py looks it up on PATH.
ENV PATH=/opt/venv/bin:/opt/node/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
