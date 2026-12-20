# ASM-03: an image with no passwd entry for the user's uid, plus the tools of the three ways out.
FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS base
RUN apt-get update && apt-get install -y --no-install-recommends libnss-wrapper openssh-client \
    && rm -rf /var/lib/apt/lists/*
COPY probe.py entry-nsswrapper.sh entry-append.sh /lab/

# (a) /etc/passwd writable by everyone, so that an entrypoint running as the uid can append to it.
FROM base AS writable
RUN chmod 666 /etc/passwd /etc/group

# (c) the entry baked at build time, the uid a build arg (the image is per user: claude-sandbox-host:NAME).
FROM base AS baked
ARG USER_NAME=node
ARG USER_UID=999
ARG USER_GID=1000
ARG USER_HOME=/home/node
RUN echo "${USER_NAME}:x:${USER_GID}:" >> /etc/group \
    && echo "${USER_NAME}:x:${USER_UID}:${USER_GID}::${USER_HOME}:/bin/sh" >> /etc/passwd
