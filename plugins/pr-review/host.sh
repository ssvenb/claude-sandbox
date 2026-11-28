# shellcheck shell=bash
# Host stage: tells the container when this run is a review the plugin started itself (web.sh),
# which is when its agent-init.sh hands the agent the reviewer's guardrails.

if [ "${SANDBOX_STARTED_BY:-}" = pr-review ]; then
  # The review runs as the reviewer's App: a github-app token of token-auth's, which GH_AUTH swaps.
  [ -n "${GH_AUTH:-}" ] || die "pr-review: a review needs a github-app token: add a {\"kind\": \"github-app\", …} entry to .plugins[\"token-auth\"].tokens."
  pass_value PR_REVIEW 1
fi
