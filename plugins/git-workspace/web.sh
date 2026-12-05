# shellcheck shell=bash
# Web stage: a pull request on one of this plugin's per-run branches, <prefix>/<yyyymmdd>-<RUN_ID>,
# belongs to that run — so the page shows it, with its CI, on that run's session row (and offers to
# close it when that session is deleted). Runs after the plugin that listed the pull requests
# (priority), and ties whatever item carries such a `branch`.

web_tie_items 'if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end'

# And the files a run changed on its branch, which web/ lists beside its chat: what host/changes.py
# says, run by the web server in the run's checkout (where a mirror plugin keeps one: web_checkout).
# Since the branch the run left: its project's base branch, else its role's target branch.
since=${BASE_BRANCH:-${TARGET_BRANCH:-}}
web_command changes "$PLUGIN_DIR/host/changes.py" ${since:+"$since"}
