# ASM-22: two containers with uv: one whose Python differs from the host's (the usual case: the official
# python image's /usr/local/bin/python3.12 against a host's /usr/bin/python3), and one whose Python is the
# very path and version of this sandbox's host (Debian trixie's /usr/bin/python3 3.13.5, as lab/021's image).
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS py312
COPY --from=uv /uv /usr/local/bin/
ENV UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1

FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747 AS samepy
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/
ENV UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
