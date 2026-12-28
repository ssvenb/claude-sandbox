# The sandbox's own images, one for each trust boundary (STK-38; ARCHITECTURE.md › One image for each trust boundary): claude-sandbox-services, -runs and -drivers, each a stage of
# this recipe, so that what is the same in them is there once. Each one's context is laid out by stack.py beside this file, never the checkout itself: checkout/ (its own code: contents.py),
# environment/ (pyproject.toml, uv.lock), certificates/ (the host's authorities) and commit. Nothing of any host or user is in an image (STK-40): the authorities are mounted into the steps
# that fetch something, each for itself alone, by which it reaches Debian's archive and Python's behind a proxy that opens TLS (STK-39).
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747 AS base
# Every package in the newest version there is, those of the base image too (CI-47).
RUN --mount=type=bind,source=certificates,target=/run/of-the-host \
    printf 'Acquire::https::CAInfo "/run/of-the-host/host.crt";\n' >/etc/apt/apt.conf.d/of-the-host \
    && apt-get update && apt-get dist-upgrade -y && apt-get install -y --no-install-recommends python3 ca-certificates \
    && rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/of-the-host
# What a program of these images checks a server against, whatever library asks (Python's requests would take a list of its own): Debian's authorities, in whose place each container is
# handed the host's (STK-16). /usr/sbin too: Debian has some programs of the plugins' there.
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin \
    HOME=/home/sandbox
# Nobody's user. A container runs with the ID of whom the stack is of, and is handed an /etc/passwd in which that one is called so too; whoever it is passes through the home directory, and
# what is mounted in it is theirs.
RUN groupadd --gid 1000 sandbox && useradd --uid 1000 --gid 1000 --home-dir /home/sandbox --no-create-home --shell /bin/sh sandbox && install -d -m 755 /home/sandbox
COPY environment/ /opt/environment/
WORKDIR /

# jq: a view is put together with it.
FROM base AS services
RUN --mount=type=bind,source=certificates,target=/run/of-the-host \
    printf 'Acquire::https::CAInfo "/run/of-the-host/host.crt";\n' >/etc/apt/apt.conf.d/of-the-host \
    && apt-get update && apt-get install -y --no-install-recommends jq && rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/of-the-host
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv --mount=type=bind,source=certificates,target=/run/of-the-host \
    if [ -s /run/of-the-host/host.crt ]; then export SSL_CERT_FILE=/run/of-the-host/host.crt; fi; cd /opt/environment \
    && UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON=/usr/bin/python3 UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1 UV_COMPILE_BYTECODE=1 uv sync --frozen --only-group services \
    && rm -r /opt/environment
COPY checkout/ /opt/claude-sandbox/
RUN python3 -m compileall -q /opt/claude-sandbox/src
COPY commit /opt/claude-sandbox.commit
USER sandbox

# jq and git: the plugins' and the agents' code; and each package that a manifest of theirs names in `hostPackages`.
FROM base AS runs
ARG HOST_PACKAGES=
RUN --mount=type=bind,source=certificates,target=/run/of-the-host \
    printf 'Acquire::https::CAInfo "/run/of-the-host/host.crt";\n' >/etc/apt/apt.conf.d/of-the-host \
    && apt-get update && apt-get install -y --no-install-recommends jq git $HOST_PACKAGES && rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/of-the-host
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv --mount=type=bind,source=certificates,target=/run/of-the-host \
    if [ -s /run/of-the-host/host.crt ]; then export SSL_CERT_FILE=/run/of-the-host/host.crt; fi; cd /opt/environment \
    && UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON=/usr/bin/python3 UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1 UV_COMPILE_BYTECODE=1 uv sync --frozen --only-group runs \
    && rm -r /opt/environment
COPY checkout/ /opt/claude-sandbox/
RUN python3 -m compileall -q /opt/claude-sandbox/src
COPY commit /opt/claude-sandbox.commit
USER sandbox

FROM base AS drivers
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv --mount=type=bind,source=certificates,target=/run/of-the-host \
    if [ -s /run/of-the-host/host.crt ]; then export SSL_CERT_FILE=/run/of-the-host/host.crt; fi; cd /opt/environment \
    && UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON=/usr/bin/python3 UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1 UV_COMPILE_BYTECODE=1 uv sync --frozen --only-group drivers \
    && rm -r /opt/environment
COPY checkout/ /opt/claude-sandbox/
RUN python3 -m compileall -q /opt/claude-sandbox/src /opt/claude-sandbox/drivers
COPY commit /opt/claude-sandbox.commit
USER sandbox
