#!/bin/sh
# Build-time install (root, during docker build). Runs only for the selected agent.
set -eu

# $AGENT_VERSION is resolved on the host (see resolve_version in src/interfaces/agent/host/agents.py); empty means latest.
# npm skips its dependencies' install scripts (node-pty, koffi): dsh's ACP agent needs none of them.
npm install -g "@deepseek-ai/dsh${AGENT_VERSION:+@$AGENT_VERSION}"

# The Agent Client Protocol SDK, which chat.mjs drives `dsh --profile acp` with for web chats. It
# lives outside any project. Major 1, as dsh's own: 2.x dropped the ClientSideConnection it uses.
npm install --prefix /opt/agent-sdk "@agentclientprotocol/sdk@^1"
rm -rf /root/.npm
