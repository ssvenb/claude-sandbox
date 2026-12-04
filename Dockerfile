# The sandbox's own Node, from the official image of the same Debian release as the base below.
ARG SANDBOX_NODE_VERSION=24
FROM node:${SANDBOX_NODE_VERSION}-trixie-slim AS sandbox-node

# Only the install scripts, so the dependency layers below are keyed on them alone: editing any
# other agent or plugin file reuses them instead of reinstalling everything.
FROM debian:trixie-slim AS installers
COPY agents /i/agents
COPY plugins /i/plugins
RUN find /i -type f ! -name install.sh -delete

# Plain Debian, no Node: the project gets the Node it asks for (project-setup's node setting), or
# none. The sandbox's own tools run on a Node of their own, below.
FROM debian:trixie-slim

# What a fresh Debian has, plus jq, which the boot scripts need. Every other tool comes from a
# plugin's install.sh (project-setup for what the repo being worked on needs).
RUN apt-get update && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        curl \
        wget \
        gnupg \
        jq \
        openssl \
        git \
        python3 \
    && rm -rf /var/lib/apt/lists/*

# The agent's user, as the node images had it: uid and gid 1000, home /home/node. entrypoint.sh
# gives it the host user's uid at boot.
RUN groupadd -g 1000 node && useradd -m -u 1000 -g node -s /bin/bash node

# Extra root CAs from the ca-certs plugin (PEM, empty when it is off), so HTTPS during the build
# works behind a TLS-intercepting proxy too. The ENV points Node and Python at the system store,
# which is a superset of their own bundles.
ARG EXTRA_CA_CERTS=
RUN if [ -n "$EXTRA_CA_CERTS" ]; then \
      printf '%s\n' "$EXTRA_CA_CERTS" > /usr/local/share/ca-certificates/sandbox-extra.crt \
      && update-ca-certificates; \
    fi
ENV NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt

# The sandbox's own Node: the agent's CLI, its chat bridge and the MCP servers run on it. It stays
# off PATH, so the agent's shell sees the project's Node (/opt/node, project-setup's node setting)
# or none, never this one; sandbox-node-bins.sh puts the commands its npm installs on PATH. Its
# npm's global prefix is /opt/sandbox-node, next to the node it runs on.
COPY --from=sandbox-node /usr/local/bin/node /opt/sandbox-node/bin/node
COPY --from=sandbox-node /usr/local/lib/node_modules /opt/sandbox-node/lib/node_modules
COPY src/contract/container/sandbox-node-bins.sh /usr/local/lib/sandbox/
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /opt/sandbox-node/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /opt/sandbox-node/bin/npx \
    && chmod 555 /usr/local/lib/sandbox/sandbox-node-bins.sh \
    && /opt/sandbox-node/bin/node --version
ENV SANDBOX_NODE=/opt/sandbox-node/bin/node \
    PATH=/opt/node/bin:$PATH

# Plugin dependencies first: they change far less often than the agent CLI's version. In three
# layers, from the heaviest and least varying to the lightest and most per-project, because a
# build arg changes every RUN after its ARG line: a project's own packages (or plugin mix) then
# rebuild only the small layers after the one they belong to, and most projects share the big one.
#
# 1. project-setup's recipes ($BUILD_TOOLS: Chromium, Playwright, Terraform...), keyed on them and
#    its install.sh alone. Empty is none: its host.sh passes the list (every recipe when its config
#    names none), so the layer is a no-op when project-setup is off.
ARG BUILD_TOOLS=
RUN --mount=type=bind,from=installers,source=/i/plugins/project-setup,target=/tmp/project-setup \
    sh /tmp/project-setup/install.sh tools

# 2. Every other plugin's install.sh. Only those in ENABLED_PLUGINS (resolved by run.sh, empty means
# all) get installed, so flipping a flag rebuilds from here. TOKEN_AUTH_KINDS is token-auth's (the
# kinds of token whose tools it installs; the default is every kind). PERMISSIONS_TOOLS is
# permissions' (the tools it may sudo). VIRTUALIZATION_DOCKER and VIRTUALIZATION_KVM are
# virtualization's switches for Docker Engine and QEMU (1: install; the default is both, as for
# every plugin, and its host.sh always says which).
ARG ENABLED_PLUGINS=
ARG TOKEN_AUTH_KINDS="github-app gcp-service-account"
ARG PERMISSIONS_TOOLS=
ARG VIRTUALIZATION_DOCKER=1
ARG VIRTUALIZATION_KVM=1
RUN --mount=type=bind,from=installers,source=/i/plugins,target=/tmp/plugins \
    set -eu; for f in /tmp/plugins/*/install.sh; do \
      [ -f "$f" ] || continue; \
      name=$(basename "$(dirname "$f")"); \
      [ "$name" != project-setup ] || continue; \
      if [ -n "$ENABLED_PLUGINS" ]; then \
        case " $ENABLED_PLUGINS " in *" $name "*) ;; *) echo "⏭️  $name (disabled)"; continue ;; esac; \
      fi; \
      echo "📦 $name"; sh "$f"; \
    done

# 3. The project's own: its Node (BUILD_NODE) and packages (BUILD_TOOLS_APT/_NPM/_PIP), all
# project-setup's (see its host.sh) and all empty when it is off.
ARG BUILD_NODE=
ARG BUILD_TOOLS_APT=
ARG BUILD_TOOLS_NPM=
ARG BUILD_TOOLS_PIP=
RUN --mount=type=bind,from=installers,source=/i/plugins/project-setup,target=/tmp/project-setup \
    sh /tmp/project-setup/install.sh extras

# Only the agent named by AGENT gets its CLI installed. AGENT_VERSION (resolved on the host, empty
# means latest) is part of this layer's cache key, so the layer rebuilds exactly when a new release
# is out; it is referenced in the RUN so the value cannot be optimised away. The CLI installs with
# the sandbox's own npm.
ARG AGENT=claude
ARG AGENT_VERSION=
RUN --mount=type=bind,from=installers,source=/i/agents,target=/tmp/agents \
    set -eu; \
    [ -d "/tmp/agents/$AGENT" ] || { echo "Unknown agent: $AGENT" >&2; exit 1; }; \
    if [ -f "/tmp/agents/$AGENT/install.sh" ]; then \
      echo "🤖 $AGENT ${AGENT_VERSION:-latest}"; \
      PATH="/opt/sandbox-node/bin:$PATH" AGENT_VERSION="$AGENT_VERSION" sh "/tmp/agents/$AGENT/install.sh"; \
    fi; \
    /usr/local/lib/sandbox/sandbox-node-bins.sh /opt/sandbox-node /usr/local/bin

WORKDIR /workspace

# Every agent's and plugin's files ship in the image.
COPY agents /opt/agents
RUN chown -R root:root /opt/agents \
    && find /opt/agents -type d -exec chmod 555 {} + \
    && find /opt/agents -type f -exec chmod 444 {} +
COPY plugins /opt/plugins
# bin/ is world-executable (the agent runs it: hooks, helpers), and everything lands root-owned
# outside /workspace, so the agent does not edit its guardrails by accident. Guardrails only: the
# agent may be root here (permissions' sudo or docker group), so nothing in the image is a boundary.
RUN chown -R root:root /opt/plugins \
    && find /opt/plugins -type d -exec chmod 555 {} + \
    && find /opt/plugins -type f -exec chmod 444 {} + \
    && find /opt/plugins -type f -path '*/bin/*' -exec chmod 555 {} +

# The frameworks the boot scripts source, the settings merger, and the base policy the plugin settings.json fragments are merged into at runtime.
COPY src/contract/container/plugins.sh /usr/local/lib/sandbox/plugins.sh
COPY src/contract/container/agents.sh /usr/local/lib/sandbox/agents.sh
# The core credential proxy's container half: its routes' loopback ports, bridged to the host's sockets.
COPY src/contract/container/credential-proxy.sh /usr/local/lib/sandbox/credential-proxy.sh
COPY src/services/credproxy/forward.py /usr/local/lib/sandbox/forward.py
# What the agents' chat bridges (agents/<name>/chat.mjs) share: the wire to the web UI.
COPY src/services/chat/chat-bridge.mjs /usr/local/lib/sandbox/chat-bridge.mjs
COPY src/services/settings/merge-settings.py /usr/local/bin/merge-settings.py
COPY src/services/settings/settings-base.json /usr/local/share/sandbox/settings-base.json
RUN chmod 555 /usr/local/bin/merge-settings.py /usr/local/lib/sandbox/forward.py \
    && chmod 444 /usr/local/lib/sandbox/plugins.sh /usr/local/lib/sandbox/agents.sh \
                 /usr/local/lib/sandbox/credential-proxy.sh \
                 /usr/local/lib/sandbox/chat-bridge.mjs \
                 /usr/local/share/sandbox/settings-base.json

# entrypoint.sh boots as root; agent-setup.sh is the part it runs as 'node'.
COPY src/boot/entrypoint.sh /usr/local/bin/entrypoint.sh
COPY src/boot/agent-setup.sh /usr/local/bin/agent-setup.sh
RUN chmod +x /usr/local/bin/entrypoint.sh /usr/local/bin/agent-setup.sh

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
