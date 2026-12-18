#!/bin/sh
# Build-time install (root): the agent's command show-mermaid on PATH (MMD-02). /opt/plugins lands
# later in the build; bin/show-mermaid needs only the image's python3.
set -eu
ln -sf /opt/plugins/mermaid/bin/show-mermaid /usr/local/bin/show-mermaid
