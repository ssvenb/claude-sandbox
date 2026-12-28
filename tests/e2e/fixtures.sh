#!/bin/sh
# Build-time fixtures for the e2e image: what run.sh and the host would otherwise provide, each plugin's in a script of its own.
set -eu
mkdir -p /run/credentials  # what the credentials service mounts there
for fixture in /tmp/fixtures/*.sh; do sh -eu "$fixture"; done
chmod 644 /run/credentials/*
