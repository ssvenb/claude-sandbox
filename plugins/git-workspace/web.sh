# shellcheck shell=bash
# Web stage: a pull request on one of this plugin's per-run branches, <prefix>/<yyyymmdd>-<RUN_ID>,
# belongs to that run — so the page shows it, with its CI, on that run's session row (and offers to
# close it when that session is deleted). Runs after the plugin that listed the pull requests
# (priority), and ties whatever item carries such a `branch`.

web_tie_items 'if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end'

# And the files a run changed on its branch, which web/ lists beside its chat: what host/changes.py
# says, run by the web server in the run's checkout (its mirror, where a plugin's host.sh asked the core for one: workspace_mirror).
# Since the branch the run left: its project's base branch, else its role's target branch (unless
# that is the run's own, {branch}, which no run is cut from).
case "${TARGET_BRANCH:-}" in *'{branch}'*) since=${BASE_BRANCH:-} ;; *) since=${BASE_BRANCH:-${TARGET_BRANCH:-}} ;; esac
web_command changes "$PLUGIN_DIR/host/changes.py" ${since:+"$since"}
# And one of them's diff since the same branch, the page's path in place of {arg} (refused unless changed).
web_command diff "$PLUGIN_DIR/host/changes.py" --diff "${since:-}" '{arg}'
