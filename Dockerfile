# The sandbox's own Node, from the official image of the same Debian release as the base below.
ARG SANDBOX_NODE_VERSION=24
FROM node:${SANDBOX_NODE_VERSION}-trixie-slim AS sandbox-node

# Only the install scripts, so the dependency layers below are keyed on them alone: editing any
# other agent or plugin file reuses them instead of reinstalling everything.
FROM debian:trixie-slim AS installers
COPY agents /i/agents
COPY plugins /i/plugins
# And apart those of the plugins that install in a layer of their own, before every other plugin or after them (install-first.sh, install-last.sh).
RUN find /i -type f ! -name 'install*.sh' -delete \
    && for phase in first last; do mkdir "/i/$phase"; for f in /i/plugins/*/install-$phase.sh; do [ ! -f "$f" ] || cp -r "$(dirname "$f")" "/i/$phase/"; done; done

# Plain Debian, no Node: the project gets the Node it asks for (a plugin's to install), or
# none. The sandbox's own tools run on a Node of their own, below.
FROM debian:trixie-slim

# What a fresh Debian has, plus jq, which the boot scripts need. Every other tool comes from a
# plugin's install.sh, what the repo being worked on needs too.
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

# Extra root CAs that a plugin hands over (PEM, empty without one), so HTTPS during the build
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
# off PATH, so the agent's shell sees the project's Node (/opt/node, where a plugin installs one)
# or none, never this one; sandbox-node-bins.sh puts the commands its npm installs on PATH. Its
# npm's global prefix is /opt/sandbox-node, next to the node it runs on.
COPY --from=sandbox-node /usr/local/bin/node /opt/sandbox-node/bin/node
COPY --from=sandbox-node /usr/local/lib/node_modules /opt/sandbox-node/lib/node_modules
COPY src/orchestration/container/sandbox-node-bins.sh /usr/local/lib/sandbox/orchestration/container/
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /opt/sandbox-node/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /opt/sandbox-node/bin/npx \
    && chmod 555 /usr/local/lib/sandbox/orchestration/container/sandbox-node-bins.sh \
    && /opt/sandbox-node/bin/node --version
ENV SANDBOX_NODE=/opt/sandbox-node/bin/node \
    PATH=/opt/node/bin:$PATH

# Plugin dependencies first: they change far less often than the agent CLI's version. In three
# layers, from the heaviest and least varying to the lightest and most per-project, because a
# build arg changes every RUN after its ARG line: a project's own packages (or plugin mix) then
# rebuild only the small layers after the one they belong to, and most projects share the big one.
#
# 1. What a plugin installs first (its install-first.sh): $BUILD_TOOLS, the recipes of tools that a
#    project asks for (Chromium, Playwright, Terraform...), keyed on them and on those plugins' scripts alone.
#    Empty is none, so the layer is a no-op while no plugin passes any.
ARG BUILD_TOOLS=
RUN --mount=type=bind,from=installers,source=/i/first,target=/tmp/first \
    set -eu; for f in /tmp/first/*/install-first.sh; do [ ! -f "$f" ] || sh "$f"; done

# 2. Every other plugin's install.sh. Only those in ENABLED_PLUGINS (resolved by run.sh, empty means
# all) get installed, so flipping a flag rebuilds from here. What a plugin passes with pass_build_arg is
# here by its name, with what installs all there is as the default: the kinds of token whose tools are
# wanted (TOKEN_AUTH_KINDS), the tools the agent may sudo (PERMISSIONS_TOOLS), whether Docker Engine and
# QEMU are (WITH_DOCKER, WITH_KVM: 1).
ARG ENABLED_PLUGINS=
ARG TOKEN_AUTH_KINDS="github-app gcp-service-account"
ARG PERMISSIONS_TOOLS=
ARG WITH_DOCKER=1
ARG WITH_KVM=1
RUN --mount=type=bind,from=installers,source=/i/plugins,target=/tmp/plugins \
    set -eu; for f in /tmp/plugins/*/install.sh; do \
      [ -f "$f" ] || continue; \
      name=$(basename "$(dirname "$f")"); \
      [ ! -f "${f%.sh}-first.sh" ] && [ ! -f "${f%.sh}-last.sh" ] || continue; \
      if [ -n "$ENABLED_PLUGINS" ]; then \
        case " $ENABLED_PLUGINS " in *" $name "*) ;; *) echo "⏭️  $name (disabled)"; continue ;; esac; \
      fi; \
      echo "📦 $name"; sh "$f"; \
    done

# 3. The project's own, which a plugin installs last (its install-last.sh): its Node (BUILD_NODE) and
# packages (BUILD_TOOLS_APT/_NPM/_PIP), all empty while no plugin passes them.
ARG BUILD_NODE=
ARG BUILD_TOOLS_APT=
ARG BUILD_TOOLS_NPM=
ARG BUILD_TOOLS_PIP=
RUN --mount=type=bind,from=installers,source=/i/last,target=/tmp/last \
    set -eu; for f in /tmp/last/*/install-last.sh; do [ ! -f "$f" ] || sh "$f"; done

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
    /usr/local/lib/sandbox/orchestration/container/sandbox-node-bins.sh /opt/sandbox-node /usr/local/bin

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

# The core's container half: each component's container/ directory, under the path it has in the
# checkout (src/<component>/container), so what sources what reads the same here and there. No
# host/ directory ever enters the image, and of the service interface, which has no sides, the client
# half's files alone (the wire, a sealed connection), never the server half's. Root-owned and read-only, like the plugins: guardrails.
#   orchestration   layer 2: the entrypoint and the part of the boot that runs as 'node'
#   services        layer 3: the agent service (the briefing, the managed policy, how a chat bridge
#                   finds its agent), the sandbox service (the chat bridges' wire), the credential
#                   proxy's forwarder; the service interface's client half
#   interfaces      layer 4: the service client (what asks the delegation service), what runs the plugins' and the agent's stages; layer 5: which of them
#                   run, in which order
COPY src/common/container /usr/local/lib/sandbox/common/container
COPY src/orchestration/container /usr/local/lib/sandbox/orchestration/container
COPY src/services/agent/container /usr/local/lib/sandbox/services/agent/container
COPY src/services/credproxy/container /usr/local/lib/sandbox/services/credproxy/container
COPY src/services/sandbox/container /usr/local/lib/sandbox/services/sandbox/container
COPY src/services/interface/__init__.py src/services/interface/wire.py src/services/interface/sealed.py src/services/interface/connection.py \
     /usr/local/lib/sandbox/services/interface/
COPY src/interfaces/service/container /usr/local/lib/sandbox/interfaces/service/container
COPY src/interfaces/plugin/container /usr/local/lib/sandbox/interfaces/plugin/container
COPY src/interfaces/agent/container /usr/local/lib/sandbox/interfaces/agent/container
COPY src/interfaces/driver/container /usr/local/lib/sandbox/interfaces/driver/container
# boot: where the entrypoint looks for the stages to run (layer 2 names no other layer): the
# driver interface's.
RUN ln -s interfaces/driver/container /usr/local/lib/sandbox/boot \
    && chown -R root:root /usr/local/lib/sandbox \
    && find /usr/local/lib/sandbox -type d -exec chmod 555 {} + \
    && find /usr/local/lib/sandbox -type f -exec chmod 444 {} + \
    && chmod 555 /usr/local/lib/sandbox/orchestration/container/entrypoint.sh \
                 /usr/local/lib/sandbox/orchestration/container/agent-setup.sh \
                 /usr/local/lib/sandbox/orchestration/container/sandbox-node-bins.sh \
                 /usr/local/lib/sandbox/services/credproxy/container/forward.py

# entrypoint.sh boots as root; agent-setup.sh is the part it runs as 'node'.
ENTRYPOINT ["/usr/local/lib/sandbox/orchestration/container/entrypoint.sh"]
