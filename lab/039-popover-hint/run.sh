#!/bin/sh
# ASM-39: popover=hint + interestfor opens on hover and focus without JS in Chromium, Firefox, WebKit?
set -eu
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
img=mcr.microsoft.com/playwright:v1.66.1-noble@sha256:6e51ecafc37cbc4a35e851b5610767561f89e7f0de7d2e91032b74a24f854199
docker run --rm -v "$here:/e" -w /e $img sh -c 'npm ci --silent 2>/dev/null || npm install --silent; node test.mjs' | tee "$here/results/run-$(date -u +%Y%m%dT%H%M%SZ).json"
