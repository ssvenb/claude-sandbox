# shellcheck shell=sh
# Agent stage: where it keeps its state.
export AN_AGENT_HOME="$HOME/.an-agent"
mkdir -p "$AN_AGENT_HOME"
