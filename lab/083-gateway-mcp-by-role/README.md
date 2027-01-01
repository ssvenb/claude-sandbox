---
tests: []
verdict: confirmed
---

# 083: MCP tools by who calls, and by their arguments

## Assumption

> Behind agentgateway a lead's container may call all tools of an MCP server and a coder's a subset, a tool call's arguments can be limited **for each caller apart** (each lead its own roles), and Claude Code uses the server through the gateway unchanged.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement).

## Hypothesis

MCP rules know the tool and the caller. Whether they know the arguments is open. It fails if a coder's call reaches the server.

## Criteria

- **Confirmed:** the server's log has only allowed calls, and Claude Code's calls are among them.
- **Refuted:** a refused call reaches the server, or Claude Code needs a change. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. Stand-ins for the orchestrator's MCP server ([mcp.py](mcp.py)) and for the model ([model.py](model.py)), which calls the tool the prompt names.

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| | Sees | `start_session` as coder | as researcher | as admin | without a role | `merge_pull_request` |
|---|---|---|---|---|---|---|
| lead (may start coder, reviewer) | 3 tools | done | **refused** | refused | refused | done |
| lead 2 (may start researcher) | 3 tools | **refused** | **done** | refused | refused | done |
| coder (may start none) | `read_session` | refused | refused | refused | refused | refused |
| third | none | refused | refused | refused | refused | refused |

Claude Code, with the server in `--mcp-config`: the same. Tools not allowed are not even offered to it.

## Verdict

**`confirmed`**: arguments can be limited, by `mcpGuardrails`, with a list for each caller. **A lead costs one line**, its address and its roles in `mayStart`; the rule itself is 5 lines, once. A caller with no line may start none: the rule then fails, and that refuses.

## Limits

- **The obvious rule fails open:** `mcpAuthorization` does not see arguments, although the reference lists `mcp.tool.arguments`. A first rule there, written to allow listings too, let `role: admin` through.
- **What needs a memory the gateway cannot do:** `maxSessions`, or that a lead reads only the sessions it started.
- Claude Code ran with `ENABLE_TOOL_SEARCH=false`, for the model's stand-in alone, which knows no tool search.

## Implications

`orchestrates` and `roles` could be rules of the gateway, a line for each lead. **`maxSessions` and who owns which session stay in the delegation service**, which then has to know the caller all the same (by path, [080](../080-gateway-path-per-session/README.md)). So the gateway is a second fence there, not a replacement.
