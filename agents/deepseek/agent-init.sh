# shellcheck shell=sh
# Agent stage (runs as 'node'). DeepSeek Harness approves every tool, path and command up front —
# the sandbox is the boundary, not the prompts — and sends no telemetry.
export DSH_PERMISSION_MODE=danger-full-access
export DSH_TELEMETRY_DISABLED=1
