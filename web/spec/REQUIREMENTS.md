# Requirements of `web`

What `web` shall do. What holds of more than one component is in [the root's requirements](../../spec/REQUIREMENTS.md).

## Installation and running

### Sessions

- **INST-04** The web UI shall list a terminal-started session among its project's sessions.

## Authentications

### The authentication file

- **AUTH-21** The web UI's menu General shall show, for each `File` field of an entry, whether its file is in place and, where it is, its kind, its size and when it was put there, and send the page nothing of its contents.
- **AUTH-07** The web UI's settings form shall offer, for an authentication setting, a choice of the names of the authentications whose type is one the setting takes.
- **AUTH-22** The web UI shall send the authentication entries' contents to the page only in the menu's General, which edits the authentication file.
- **AUTH-41** The web UI's menu General shall show, as text to copy, all that the user has to register with Google: the issuer (AUTH-37); the key set, the public halves alone as a JSON Web Key Set, as a file to download too; and, filled in, the `gcloud` commands that switch on the services it takes, make in a Google project of its own a workload identity pool for this sandbox alone and in it one provider, with that issuer, that key set and the mapping `google.subject=assertion.sub`, print the provider's name (AUTH-38) and put a changed key set in place of the one there.
- **AUTH-42** The web UI's menu General shall show beside each entry on the sandbox's own identity its subject (AUTH-40) and, as text to copy, the `gcloud` command that gives that subject alone (`principal://iam.googleapis.com/projects/<number>/locations/global/workloadIdentityPools/<pool>/subject/<subject>`) the role `roles/iam.workloadIdentityUser` on the entry's service account, and say that an entry with another name or another service account needs the command anew, and that what was given before stays at Google until it is taken away there.

## Web UI

### Installation and launch

```bash
./install.sh              # then the web UI is at http://127.0.0.1:8787, also after a boot  (--port N, --bind HOST, --allow-host NAME)
```

In the stack the web UI is up to three programs, each in a container of its own ([which does what](../../drivers/web/spec/ARCHITECTURE.md#the-web-uis-container)):

- The **web server** is the browser's one address. It hands out the pages and passes everything else on.
- The **web driver** (`drivers/web`), which these requirements call the web UI server, gets everything else from it: the API, the WebSockets, the relay of the demos and of the plugins' page servers. **The web UI's container** is this one's.
- With `--sign-in`, the **sign-in** (oauth2-proxy, WEB-15) stands in front of the web server.

A web UI server that a developer or a test starts from a checkout (`serve.sh`) stands alone, and hands out the pages itself (WEB-343).

- **WEB-06** The web UI shall treat each project file that the sandbox service keeps (CFG-29) as a project.
- **WEB-07** The web UI shall need nothing on the host but what INST-08 names, `gh` and Node not among it.
- **WEB-08** When `serve.sh` starts the web UI server and uv is installed, it shall first sync the checkout's uv environment with its lock file, and stop with exit status 1 if that fails.
- **WEB-245** If uv is not installed and the checkout has no uv environment, then `serve.sh` shall stop with an error message naming uv, and exit status 1.
- **WEB-09** If the web pages have not been built, then a web UI server started from a checkout (WEB-343) shall answer a request for a page (`/`, `/chat`, `/panel`, `/page`) that SEC-75 lets through with status 503 and a text that names `npm ci && npm run build` in `web`.
- **WEB-10** When the web server's image is built (STK-34), or `npm ci && npm run build` is run in `web`, and WEB-291 does not stop it, the build shall produce, with Node 20.19 or later and npm, the web pages that the web server hands out (`web/dist`).
- **WEB-343** Where a web UI server is started from a checkout (`serve.sh`), it shall hand out the pages that lie beside it (`web/dist`) itself, as WEB-340 says of the web server, to requests that SEC-75 lets through, so that a developer and the tests need no web server; it cannot use the installed stack, of which the user's home has neither the environment file nor the driver's token (STK-29) and the host no port of a service's but the sandbox service's (STK-10): without an environment file it refuses to start, as INST-91 says, and without a token it answers what needs a service with an error that names the token's file and `./install.sh` (SEC-100), so that it works with the services alone whose addresses it is given with a file and a token of their own, as the tests give them; in the stack it has no pages (STK-05) and hands out none.
- **WEB-289** Where a plugin's web part has a `package.json` and a `package-lock.json` of its own beside its `index.tsx` (`plugins/<name>/web/`), the build of the web pages (WEB-10) shall install the packages that `package.json` lists, as that `package-lock.json` pins them, and bundle them into the web pages, so that the plugin's web part imports them by name.
- **WEB-290** The core's `web/package.json` and `web/package-lock.json` shall name no package that only plugins' web parts import.
- **WEB-291** If a plugin's web part has a `package.json` but no `package-lock.json` beside it, or a package it lists cannot be installed as that lock file pins it (not to be had, or not matching the checksum the lock file gives), then the build of the web pages shall stop with an error message naming the plugin and the package, produce no web pages, and exit with status 1.
- **WEB-11** The web UI shall pick its page by the address: `/` shall show the dashboard, `/chat#<id>` the conversation of session `<id>`, `/panel#<id>/<side>` that session's left panel (`left`: what its project's plugins show, the changed files) or its right one (`right`: its side chats) in a tab of its own (WEB-97), and `/page#<id>/<plugin>/<page>`, optionally followed by `/<argument>`, a plugin's page for that session (WEB-283).

### Demo servers behind sign-in

- **WEB-20** While behind the sign-in, the web UI shall serve each session's demo server behind the same sign-in on its own subdomain `https://<RUN_ID>-<port>.<host>/`, which requires a DNS record and TLS certificate for `*.<host>` (over NetBird: a wildcard DNS record for the peer's address).
- **WEB-23** The sandbox shall publish no port of a demo container on the host: a demo shall be reached from outside its networks through the web UI server's relay alone (WEB-20, WEB-330, WEB-331).
- **WEB-332** The web UI shall link a session's demo at `http://<RUN_ID>-<port>.localhost:<the port the page was opened at>/` where the page was opened on a loopback address or `localhost`, at `https://<RUN_ID>-<port>.<host>/` where it was opened behind the sign-in (WEB-20), at the port of WEB-331 on the host name the page was opened by where the web UI server has opened one, and else (a page opened by a name of WEB-05 while the server listens on loopback alone, behind the user's own proxy, say) at `<RUN_ID>-<port>.` before the host name and port the page was opened at, with the page's own scheme (WEB-330), a link that does not work where `--allow-host .<host>` alone allows that host name (WEB-122): it is answered with 403 (SEC-75), and with 502 once no live demo has that run and port (WEB-249).
- **WEB-26** When a user signs in from a demo's page (an expired cookie), the web UI shall land them on the dashboard, after which the demo's tag and button work.

### Dashboard: starting a session

- **WEB-27** The web UI home page shall be a dashboard of all the user's sandboxes.
- **WEB-28** The dashboard shall show on top a box to start a session by writing its first message, with the picks of what it starts beside it.
- **WEB-206** The start box shall offer its picks in the order role, project group, project, branch.
- **WEB-154** Where more than one project group exists, the start box shall offer a pick of the project group; where one exists, it shall show that group's name in place of the pick.
- **WEB-155** The start box's project pick shall offer only the picked group's projects.
- **WEB-207** Where the picked role orchestrates the picked project group, the start box shall offer, in place of the project pick, a **Repo** pick of **All** and each of the group's projects, and, only while a project is picked in it, the branch pick of WEB-30 for that project: starting starts the group's run, on no project where **All** is picked.
- **WEB-307** When the user picks a role that orchestrates the picked project group, the start box's **Repo** pick shall take the project picked before (such as by a project's **+**, WEB-34), and **All** where none was picked.
- **WEB-29** Where more than one role exists, the start box shall offer a pick of the role the session runs as, defaulting to the first role of `roles.json` (opened by a project's **+** while `defaultRole` is set: WEB-310, WEB-311); where one exists, it shall show that role's label in place of the pick.
- **WEB-310** When the user clicks a project's **+** while `defaultRole` (WEB-309) names a role of `roles.json` and more than one role exists, the start box shall preselect that role in its role pick and let the user pick another.
- **WEB-311** If `defaultRole` names a role that `roles.json` does not hold, then the start box opened by a project's **+** shall preselect the first role of `roles.json`, as while `defaultRole` is unset.
- **WEB-123** The start box shall let every project of a defined project group be started as every role but one that orchestrates the project's group (WEB-207).
- **WEB-30** While the start box offers a project pick, it shall offer a pick of the branch the session works on: **New branch** (the default: a branch of its own), or any branch of the chosen project's remote but the repo's default branch, with or without a pull request, on which the session works and pushes (`run.sh --branch`, given again on resume).
- **WEB-148** The start box's branch pick shall be searchable by the branch's name and its label.
- **WEB-149** The start box shall list the branches by their last commit, newest first.
- **WEB-150** Where a session of the project, running or ended, works on a branch (the branch its run's record keeps, SET-82), the start box shall label the branch with the role and the title of the latest started such session.
- **WEB-151** Where a branch has an open pull request, the start box shall label it with the pull request's number.
- **WEB-152** If the project's branches cannot be listed, then the start box shall say why and still offer **New branch**.
- **WEB-329** If the project's view lists no branches and says that the last call of a source named `branches` failed (POLL-39), then the start box shall give that source's reason, as the view says it, as why the branches cannot be listed (WEB-152), and not say that no plugin of the project lists its branches.

### Dashboard: running sessions and projects

- **WEB-31** The dashboard shall show, under the orchestrators band on the left, what is **running now** on the projects: a **window** per running session, under the heading of its project group, then of its project, then of the branch it works on (a project of no defined project group: WEB-174).
- **WEB-32** Each running session's window shall say what it was asked and what it is doing right now and, top right, its stop button.
- **WEB-163** Where a running session's branch (the branch its run's record keeps, SET-82) has an open or a merged pull request in the session's project, the dashboard shall show the pull request on that branch's heading in running now, a merged one marked **Merged** and an open one with its CI status as the project's view last had it (POLL-13).
- **WEB-229** Where a running session has a demo, the dashboard shall show a **demo** tag on the heading of the session's branch in running now, beside the pull request's (WEB-163).
- **WEB-230** When the user clicks a branch's **demo** tag, the web UI shall open the demo at the address the demo button in the session's chat opens (behind the sign-in, the demo's subdomain, WEB-20).
- **WEB-231** While a running session with a demo has no branch known (WEB-166), the dashboard shall show no **demo** tag for it, neither on a heading nor in the session's window, until its branch is known: the demo button in the session's chat reaches the demo meanwhile.
- **WEB-164** The dashboard shall list a project's branches in running now by the latest start of their running sessions, newest first.
- **WEB-165** The dashboard shall list a branch's running sessions with those waiting on the user's answer first, then working, starting and idle ones, the newer first within each.
- **WEB-166** While a running session's branch is not known, the dashboard shall show its window under its project, after the project's branches, with no branch heading.
- **WEB-33** While no project's session is running, the dashboard shall omit the running-now side and let the projects take the width.
- **WEB-34** The dashboard shall show on the right every listed **project**, under the heading of its project group (a project of no defined project group: WEB-173), with what its plugins list (its issues), its ended sessions at the foot of its panel, and, where its project group is defined, a **+** button that opens the start box with its project group and the project picked.
- **WEB-167** The dashboard shall show, under the start box and across the page's width, an **orchestrators** band with a window per run of a project group, running or ended, under the heading of its project group.
- **WEB-308** Where a run of a project group was started on a project, the orchestrators band shall show on its window the project's name and the branch the run works on (`RUN_BRANCH`, SET-80).
- **WEB-345** Where a session is a run of a project group that was started on a project, its chat's header shall show, beside the project group's name, the project's name and the branch the run works on (`RUN_BRANCH`, SET-80), and where the run was started on no project (**All** in the **Repo** pick, WEB-207), the project group's name with no project and no branch.
- **WEB-168** The orchestrators band shall show an ended run's window greyed out, with a **Resume** button in place of the stop button where the run's record keeps its own branch name (SET-78, SET-81).
- **WEB-169** The orchestrators band shall list a project group's running runs first (in the order of WEB-165), then its ended runs, the latest first.
- **WEB-170** The orchestrators band shall lay its windows out in one row that scrolls sideways when wider than the page.
- **WEB-317** The dashboard shall show every session's window, in the orchestrators band (WEB-167) and in running now (WEB-31) alike, at one and the same height, at every window width, whatever the window shows.
- **WEB-318** If a session window's text (its title, its project and branch (WEB-308) or what it is doing (WEB-32)) does not fit its one line, then the dashboard shall cut it off at the line's end, marked by an ellipsis (`…`), and show the whole text in the window's extended view (WEB-322).
- **WEB-319** When the user clicks anywhere on a session's window, in the orchestrators band (WEB-167) and in running now (WEB-31) alike, other than on its buttons (such as **Stop**, WEB-102, **Delete**, WEB-294, **Resume**, WEB-168, and its info button, WEB-322) and its badges that have an action of their own (one that a plugin lists with a link, say), the web UI shall open that session's conversation (`/chat#<id>`, WEB-11).
- **WEB-320** The dashboard shall show on each session's window, in the orchestrators band (WEB-167) and in running now (WEB-31) alike, no more than: a bar 4 px deep along its top edge in the session's status colour (amber while it is working or starting, the question colour while it asks a question, green while it is idle); its title on one line and its buttons (WEB-32, WEB-168) on the first line; what it is doing on one muted line; one row of icon badges (WEB-321); and, where WEB-308 applies, the project and branch as `project · branch` on one muted monospaced line.
- **WEB-321** The dashboard shall show each item of a session's window that is not its title, what it is doing, its project and branch or its buttons (its role, its server lamp, what a plugin has it show beside, a VM say, its orchestrator and, in the orchestrators band (WEB-167) only, its pull requests with their count) as an icon badge with no text other than a count, save the role badge's monogram (WEB-324), each with an `aria-label` that names it; a window in running now (WEB-31) shall show no pull-request badge, its pull request being on its branch's heading (WEB-163).
- **WEB-322** When the user clicks a session window's info button (an (i) icon button in the window's button row beside **Stop** or **Resume** and **Delete**, with the `aria-label` "Session details" and an `aria-expanded` that is `true` while the extended view is open), the dashboard shall toggle beside the window a popover, its extended view, showing the session's whole title (its entire first message), the whole of what it is doing (its entire last message), its project and branch (WEB-308), the name of its role (not the role's description), the line "Started by orchestrator <id>" where an orchestrator started it, and the name of each of its badges (WEB-321), and not the session's status; the extended view shall not open when the pointer rests on the window or the window takes keyboard focus.
- **WEB-323** When the user presses Escape, clicks outside a session window's extended view (WEB-322) or clicks its info button again, the dashboard shall close the extended view.
- **WEB-324** The dashboard shall show a session window's role badge (WEB-321) as a round badge holding the monogram of the role's label (for a label of two or more words split at white space, the first letters of its first two words, both upper case, such as `CA` for "Coding agent"; for a one-word label, its first two letters, the first upper case and the second lower case, such as `Re` for "Reviewer"; for a one-letter label, that letter in upper case), with an `aria-label` and a `title` that name the role, filled with a colour taken from a fixed palette by the role's name alone, so that a role of the same name always gets the same colour with no setting per role in `roles.json`, each palette colour giving the monogram a contrast ratio of at least 4.5:1 in the light and the dark theme alike.
- **WEB-325** The dashboard shall show nothing in a session window's extended view (WEB-322) cut off with an ellipsis: its text shall wrap, its project and branch shall stand apart from what the session is doing in a monospaced chip of their own, and where the extended view is taller than the room beside the window it shall scroll.
- **WEB-171** While no run of a project group is listed, the dashboard shall omit the orchestrators band.
- **WEB-172** The dashboard shall order the project groups as `groups` in `settings.json` lists them, a project group's projects by name, and the projects of no defined project group (WEB-173) after all of them, by name.
- **WEB-173** If a project's file names no project group, or one that `groups` in `settings.json` does not define (which no save and no import takes, CFG-19), then the dashboard shall still list the project, after the project groups' projects and under no project group's heading, with an error on its panel naming the group it names (or saying it names none) and the groups `settings.json` defines.
- **WEB-174** The dashboard shall show the running sessions of a project of no defined project group (WEB-173) in running now after the project groups', under its project's heading and under no project group's.
- **WEB-35** The web UI shall not offer a shell on the host machine, since the server runs as the user and a shell would be the user's account to anyone who reaches the page.
- **WEB-36** Sessions shall be held by the [session daemon](../../src/services/sandbox/spec/ARCHITECTURE.md#the-session-daemon), not the web UI server, so a restart of the server (an update, say) cuts no session off.
- **WEB-124** The dashboard shall show the sessions something else started for the user too.
- **WEB-37** When the web UI server starts, it shall resume each chat session whose holder went without saying how it ended (the machine rebooted; the sandbox service says so as SBX-28 and SBX-34 say), as soon as Docker answers or once it has waited 300 s for it, and the session shall carry on as it was.
- **WEB-240** If a session's holder recorded that the session's process ended but not its exit status (the exit file it left is empty or unreadable: the holder was killed while writing it), then the session daemon shall take the session back as ended, with exit status -1, rather than drop it or resume it (WEB-37).

### Dashboard: plugin-provided project content

- **WEB-38** The web UI shall draw what a project shows beyond its sessions from the project's view, which the polling service composes from the sources of the project's enabled plugins (POLL-13), not from the web UI itself.
- **WEB-232** While the web UI server runs, it shall want every project (WEB-06) from the polling service (POLL-06), naming no interval.
- **WEB-234** When the user clicks **Delete** of a session, the web UI shall fetch what to offer to tidy up before it shows the delete dialog (WEB-294), and the web UI server shall have the polling service refresh the session's project (POLL-17) before it lists those offers, so that a pull request opened a moment before is offered too.
- **WEB-39** When a plugin is switched off for a project, the web UI shall no longer show that plugin's part of the page.
- **WEB-41** The dashboard shall make each listed pull request and issue a link to its GitHub page, opening one tab per item.
- **WEB-125** When a listed pull request's or issue's tab is already open, the dashboard shall bring that tab to the front instead of opening another.
- **WEB-192** The changed-files list shall show the files in a tree of their folders, each file by its name with its full path on hover, its status (`A` added, `M` modified, `D` deleted) and its lines added (`+n`) and removed (`−n`), each count only where it is above 0.
- **WEB-193** Where a changed file is binary, the changed-files list shall show "binary" in place of its line counts.
- **WEB-194** While a tab that shows the changed-files list (the chat's, or its left panel's own, WEB-97) is in view, the web UI shall refresh the list every 3 s.
- **WEB-195** When the user clicks a file in the changed-files list, the web UI shall open that file's diff in a browser tab of its own for the session and the file (a plugin's page, WEB-283), leaving the chat's tab as it was.
- **WEB-196** The web UI shall take a file's diff against the same base the changed-files list counts from.
- **WEB-198** The diff shall show only the changed parts, each with up to 3 unchanged lines before and after it.
- **WEB-199** While the window is at least 1200 px wide, the diff shall show the old and the new lines side by side.
- **WEB-200** While the window is narrower than 1200 px, the diff shall show one column, with the removed lines above the added ones.
- **WEB-201** While a diff's tab is open, the web UI shall keep showing the file as it was at the last click on it in the changed-files list, which opened the tab or brought it to the front (WEB-284).
- **WEB-202** When the diff opens, the web UI shall show its first 1000 rows, changed and unchanged lines alike (side by side, a row pairs an old line with a new one).
- **WEB-203** While rows of the diff are left unshown, the web UI shall offer a **Show 1000 more lines** button that shows the next 1000.
- **WEB-204** If the changed-files list marks the file as binary, then the web UI shall say so in place of a diff, without asking the server.
- **WEB-205** If the changed-files list counts more than 10,000 lines added and removed for the file, then the web UI shall say the changes are too large to show, without asking the server.
- **WEB-175** If the diff cannot be fetched (the run's container is gone, say), then the web UI shall say so in place of the diff.
- **WEB-161** The dashboard shall show an open or a merged pull request (a merged one marked **Merged**) on the row of every listed ended run whose record keeps the pull request's head branch as the branch the run works on in the pull request's project (SET-82), on its latest session's row, and on no run that has a running session.
- **WEB-162** While no listed run's record keeps an open pull request's head branch as the branch the run works on in the pull request's project (SET-82), the dashboard shall list the pull request under its project's pull requests.
- **WEB-274** Where an open pull request listed under its project's pull requests (WEB-162) is not on a per-run branch, the dashboard shall give it a **Start from this branch** button that opens the start box with its project group and project picked and, as the branch, a new branch cut from the pull request's branch (`run.sh --base`).
- **WEB-44** Where an open pull request listed under its project's pull requests (WEB-162) has as its head branch the branch that a run whose record this machine keeps works on in the pull request's project (SET-82; such as a run kept after its last session was deleted, SVC-54), and that run's record keeps its own branch name (SET-81), the dashboard shall give the pull request a **Resume** button for that run.
- **WEB-312** When the user clicks a pull request's **Resume** (WEB-44), the web UI shall resume (`run.sh --resume <RUN_ID>`) the top orchestrator run of the pull request's run: following the parent runs the records keep (SET-83) up to the run with no parent, and the pull request's run itself where it has no parent, each with the role and the parent its record keeps (SET-84).
- **WEB-313** If a parent run that a pull request's **Resume** follows (WEB-312) has no record on this machine any more, then the web UI shall resume the last run on the way up that has one (the pull request's run itself where its own parent has none), with the role and the parent its record keeps (SET-84).
- **WEB-314** Where more than one run's record matches a pull request (WEB-44), the dashboard shall give its **Resume** for the run last started or resumed (SET-87).
- **WEB-315** If the run that a pull request's **Resume** would resume has a running session, then the web UI shall open that session's chat instead of starting another.
- **WEB-316** Where an open pull request listed under its project's pull requests (WEB-162) has a head branch that no run whose record this machine keeps works on in the pull request's project (SET-82: the run was forgotten, or ran on another machine), or only runs whose records keep no own branch name do (SET-81), the dashboard shall give the pull request a **Continue on this branch** button that opens the start box with its project group and project picked and, as the branch, the pull request's head branch itself, on which the started session works and pushes (the existing-branch pick of WEB-30), not a new branch cut from it (WEB-274).
- **WEB-127** While no session of an ended session's run is running, the dashboard shall give the ended session a **Resume** button, where it has a RUN_ID and its run's record keeps its own branch name (SET-78, SET-81).
- **WEB-45** When the user clicks an issue's **Resolve**, the web UI shall start a new session whose first message (`run.sh --task`) names the issue and tells the agent to read it with its comments (`gh issue view <n> --comments`), to ask the user about each open question or decision it lists before changing anything, and then to fix it with tests, push and open a pull request that closes it (`Closes #<n>`).
- **WEB-176** Where the plugin that lists an issue names a role for its **Resolve** (the item's `start.role`), the web UI shall run an issue's **Resolve** as that role, without asking.
- **WEB-177** When the user clicks an issue's **Resolve** while the plugin that lists it names no role for it and `roles.json` holds more than one role, the web UI shall ask which role to run it as, listing every role of `roles.json` by its label and description, and start nothing before one is picked.
- **WEB-178** When the user cancels the role prompt of **Resolve**, the web UI shall start nothing.
- **WEB-179** When the user clicks an issue's **Resolve** while the plugin that lists it names no role for it and `roles.json` holds one role or none, the web UI shall run it as that role, or with no role, without asking (as WEB-29).
- **WEB-180** If the role that the plugin names for a **Resolve** is one that `roles.json` does not hold, then the web UI shall start nothing on **Resolve** and show an error naming the role and the **General** sheet, where a plugin has such a setting.
- **WEB-181** Where the role **Resolve** runs as (set or picked) orchestrates the project's group, the web UI shall start a new run of that project group as that role on the issue's project with a branch of its own (**New branch**), not a session on the project.
- **WEB-182** When **Resolve** starts a project group's run, the web UI shall give it as its first message the issue's task (WEB-45) preceded by the project's name and its repo, so that the orchestrator knows where to start its sessions.
- **WEB-183** Where the role **Resolve** runs as does not orchestrate the project's group, or the project is of no defined project group (WEB-173), the web UI shall start a session on the project as that role (WEB-45).
- **WEB-292** The web UI shall take which project groups a role orchestrates from the web UI server's answer for the role (`RoleInfo.orchestrates`), and read no role setting to work it out itself.

### Claude sign-in state

- **WEB-47** When the dashboard loads, and each time it comes back into view while no sign-in dialog is open, the web UI shall check, for each agent that has a sign-in (AGT-92) and that a project group runs with no `auth` in its profile, whether it is signed in (AGS-11).
- **WEB-48** If the check of WEB-47 finds an agent signed out and the user has not answered **Not now** for that agent in that browser since a check last found it signed in (WEB-49), then the dashboard shall ask whether to sign in to it, naming the agent, with the answers **Sign in to <agent>** and **Not now**.
- **WEB-49** When the user answers **Not now**, the dashboard shall not ask again for that agent in that browser, reloads included, until a check has found it signed in once more.
- **WEB-250** If the check of WEB-47 cannot tell for an agent (the command fails to run or does not answer in time), then the dashboard shall not ask for that agent.
- **WEB-277** If an agent's after-sign-in hook fails (AGT-81) after the user signed in on the dashboard, then the web UI shall leave the sign-in signed in and show on the dashboard a warning naming the agent and the hook's failure message.

### Project settings form

- **WEB-50** When the user clicks a project's gear button, the web UI shall open the project's settings, saved to the project's file (its repo and its project group among them).
- **WEB-128** The project's settings form shall show only the settings made in that project's file (a role's and this machine's are in their own forms).
- **WEB-51** The settings form shall be drawn from what the sandbox, each agent and each plugin declare (see [Declaring settings](../../src/interfaces/driver/spec/ARCHITECTURE.md#declaring-settings)): a switch per plugin and, per setting, a toggle, text field, number field, dropdown, list or name/value editor.
- **WEB-52** Where a setting declares a default, the settings form shall show the default while the setting is unset: as the placeholder of a text or number field, as the state of a switch, as the choice of a dropdown.
- **WEB-53** The settings form shall offer a filter that narrows the form.
- **WEB-54** The settings form shall offer a **JSON** view that edits the whole file (a role's form: the role's entry of `roles.json`).
- **WEB-55** When settings are saved, the stack's executor (USR-19) shall check every declared value against its type before writing.
- **WEB-56** When settings are saved from the form, the web UI shall keep whatever the file holds that the form has no control for.
- **WEB-57** When a settings file is saved, the next session shall read the file.
- **WEB-146** Where a list setting's items are of type `role`, the settings form shall show a checkbox per role of `roles.json`, leaving out the role being edited, and a ticked checkbox for each role the list names that `roles.json` does not hold, marked as no such role, so that it can be taken out (WEB-185).
- **WEB-184** Where a setting (not a list) is of type `role`, the settings form shall show it as a dropdown of the roles of `roles.json`, by label, leaving out the role being edited, and, where the setting names a role that `roles.json` does not hold, that role too, marked as no such role, so that another can be picked (WEB-185).
- **WEB-185** If a setting of type `role`, or a list setting whose items are of type `role`, is saved naming a role that `roles.json` does not hold, then the stack's executor (USR-19) shall refuse to save it, naming the role.
- **WEB-279** When a role is deleted that a setting of type `role` or a list setting of roles of another role still names, the web UI shall delete it and leave that other role's settings as they are, so that saving the other role is refused (WEB-185) until the deleted role is taken out of them.
- **WEB-156** Where a list setting of checkboxes declares `"default": "all"`, the settings form shall show every box ticked while the setting is unset, and leave it unset when every box is ticked.

### Settings menu

- **WEB-58** The web UI shall offer a menu (a sidebar on a desk, **⋯** on a phone) that opens the settings, a sheet per layer.
- **WEB-59** Every settings sheet shall be headed by its path (e.g. `Projects / work / my-app`), with the layers above it linking back to them.
- **WEB-60** Where a settings form has more than one section, the web UI shall list them in a nav on its left (in a window narrower than 900 px, along its top) and show the one picked there.
- **WEB-130** Where a plugin is switched off, the settings form shall show its title and its settings faded, and its settings shall take no input.

#### General

- **WEB-62** The **General** sheet shall hold this machine's settings: the user's [authentications](#authentications), an entry each with the fields of its type, the sandbox's registration with Google (AUTH-41, AUTH-45), and the rest of this machine's settings (`settings.json`: what the agents and the plugins declare for it).
- **WEB-63** The **General** sheet's JSON view shall hold both files, under `auth` and `machine`.
- **WEB-309** The web UI shall take the role a project's **+** preselects in the start box (WEB-310) from `defaultRole`, a setting of this machine at the top level of `settings.json` (the menu's **General**, labelled **Start sessions as**) of type `role`: the name of a role of `roles.json`, unset by default, which shows as **First role**.
- **WEB-335** The **General** sheet shall show under **Server** the commit that the web UI runs (STK-38) and, as text to copy, the commands that update it on the machine, each under what it is for: the stack's command (STK-47) for a bugfix, and for a newer minor or major version those that fetch and unpack the newest archive, its `sudo ./install-host.sh --user NAME`, and, for `run.sh`, its `./install.sh` with the flags the stack was last brought up with, `--skip` among them (INST-161; of the sign-in's secrets the variables' names alone); where the stack was brought up from a clone, `git pull` and `./install.sh` with these flags in place of all of them; and shall offer no button that updates or restarts anything.

#### Projects

- **WEB-65** The **Projects** sheet shall list the project groups, each with its projects, letting a group be added first and its projects (a name and its repo) under it, all added and deleted at once.
- **WEB-66** When a project is deleted, the web UI shall delete only the project's file.
- **WEB-67** If a project to be deleted has sessions, then the web UI shall refuse the deletion.
- **WEB-68** When a project group is deleted, the web UI shall delete its settings with it.
- **WEB-69** If a project group to be deleted still contains a project or a role, then the web UI shall refuse the deletion.
- **WEB-70** When a group's row is clicked, the web UI shall open the group's settings (`groups/<name>.json`: who works on the repo, for every project of it).
- **WEB-158** The group's settings shall offer its `agent` as a dropdown of the agents shipped, and its `agentProfile` as a dropdown of that agent's profiles.
- **WEB-131** When a project's row is clicked, the web UI shall open the project's settings.

#### Agents

- **WEB-71** The **Agents** sheet shall have a section per agent, showing what it takes from this machine (its profiles, in `settings.json`; whether it is signed in, where it has a sign-in, with the button that signs in) and what the agent adds.
- **WEB-159** The **Agents** sheet shall list each agent's profiles in order, letting a profile be added, moved, deleted and edited as a form of its settings (SET-46).
- **WEB-160** If a profile to be deleted is named by a group's `agentProfile`, then the web UI shall refuse the deletion, naming the groups.
- **WEB-73** When the user pastes the code that the sign-in page ends on into the dialog on the dashboard, the web UI shall sign the agent in, unless its sign-in shows a code itself (WEB-344).
- **WEB-339** While the image for an agent's sign-in is being built (SBX-58), the web UI shall show no empty tab, but say in the sign-in's dialog that the agent's image is being built first, show there what the build prints as it prints it, as WEB-87 has a session's chat show it, and, once the sign-in address is there, offer it in the dialog as a link that opens in a new tab; if the build fails, then the dialog shall say so with the build's last lines.
- **WEB-344** Where an agent's manifest says that its sign-in shows a code to be typed in at the sign-in page (`"signInCode": "shown"`), the web UI shall show that code and the page's address, as a link that opens in a new tab, in the sign-in's dialog, ask for no code, and within 2 s of the command's end close the dialog as signed in, where it ended with exit status 0 and left a login (USR-23), or else show there why it failed.
- **WEB-132** When the user signs in to an agent again, the running sessions that use its login shall use the new one for every request to that agent's API that comes 2 s or more after the sign-in, without a restart.

#### Roles

- **WEB-74** The **Roles** sheet shall list the roles (`roles.json`), added and deleted at once, each opening as a form of its label, description, briefing and triggers (WEB-326), a switch for whether its sessions get a demo (`demo`; off by default), and a section per project group with its authentication methods, model and reasoning effort there.
- **WEB-326** The role form shall show the role's triggers (`triggers`, ORC-269) as a list, each with its event name and its message, let the user add a trigger, change its event name and its message, and remove it, and offer as event names those that the manifest of any plugin under `plugins/` declares (PLG-68), enabled or not, while taking any other name typed in.
- **WEB-275** The role form's section for each project group shall show a switch per plugin that a role enables for a project group (its manifest's `scope` is `role`), saved to the role's `groupSettings.<group>.plugins.<name>.enabled`, and a switch for whether the role orchestrates the group, saved to `groupSettings.<group>.orchestrates`.
- **WEB-186** Where a project group's agent takes a reasoning effort (SET-57), the role form's section for that group shall offer the role's effort as a dropdown of `low`, `medium`, `high`, `xhigh`, `max`.
- **WEB-187** Where a project group's agent takes a model (SET-77), the role form's section for that group shall offer the role's model as a dropdown of the models the agent's API lists (WEB-188), and take no model typed in.
- **WEB-189** If the group's agent's models cannot be listed (no credential, no answer, an error), then the role form shall say why and offer no change to the role's model for that group.
- **WEB-190** If the role's saved model for a project group is not among the models the agent's API lists, then the role form's model dropdown shall show no model selected, with a note that the saved model is no longer offered.
- **WEB-191** When the user saves the role form while a project group's model dropdown shows no model selected because the saved model is no longer listed (WEB-190), the web UI shall save the role without that group's `model` in `roles.json`, so that its runs start on the agent's default model.

### Session chat

- **WEB-75** When a session is opened, the web UI shall show it in a browser tab of its own as a **chat**.
- **WEB-76** The chat shall show the user's messages, the agent's answers (markdown, streamed as it writes), a **Thinking** line while the agent thinks (**Thought** once done, without what it thought), and a line per tool call that opens to show what went in and what came back: an edit as a diff, a command with its output, a subagent with its own calls inside.
- **WEB-77** The chat shall render markdown without ever rendering it as HTML.
- **WEB-78** The chat shall show the agent's plan above the composer.
- **WEB-79** When the agent asks the user a question, the chat shall show it as a card with its choices.
- **WEB-80** When the user types `/` in the composer, the chat shall offer the agent's own slash commands and skills.
- **WEB-213** Where the session's agent lists models, the composer shall offer them as a dropdown showing the model the session runs on: at start, the role's or the agent's default.
- **WEB-214** Where the session's agent lists reasoning effort levels for the model it runs on, the composer shall offer them as a dropdown showing the effort the session runs on: at start, `start_session`'s, else the role's, else the agent's default.
- **WEB-215** If the session's agent lists no models, or no effort levels for the model it runs on, then the composer shall leave out that dropdown.
- **WEB-216** When the user picks a model or an effort in the composer, the session's agent shall run on it from its next turn on.
- **WEB-217** A model or effort picked in the composer shall change only that session: the web UI shall write nothing of it to `roles.json` and change no other session's model or effort.
- **WEB-219** If a resumed session's agent no longer offers the model the session last ran with (SET-75), then the chat shall show a warning naming that model, and the agent shall run on its role's current model (SET-77), else on its default.
- **WEB-82** When the user clicks the stop button or presses **Esc**, the web UI shall interrupt the agent.
- **WEB-83** When the user clicks a session whose tab is already open, the web UI shall bring that tab to the front instead of opening a second one.
- **WEB-282** Where a plugin with a page part (its `web/index.tsx`) is among a session's enabled plugins (WEB-305), the web UI shall give that part the session's tool calls as the chat holds them (WEB-138), each with what went in and what came back (WEB-76), on the session's chat and on the plugin's pages of the session (WEB-283), whatever agent the session runs.
- **WEB-305** The web UI shall take a session's enabled plugins, by which it decides which plugins' web parts it gives that session on its chat and panels (the chat's `useChat`, and the `bar`, `actions` and `aside` slots), from the plugins the session's run started with (the `ENABLED_PLUGINS` of the environment the run was opened with on the sandbox service, SVC-34, which that service answers the driver while the run is open; the ones its boot line names), including those its role alone switches on for its project group, not from its project's view resolved without a role.
- **WEB-306** If a plugin is not among the plugins a session's run started with (WEB-305), then the web UI shall give that plugin's web part no session on that session's chat and panels, even where the plugin is enabled for the session's project.
- **WEB-283** Where a plugin's page part declares a page, when the user clicks a control of that plugin's on a session's chat or panel that opens the page, the web UI shall show the page for that session in a browser tab of its own (`/page#<id>/<plugin>/<page>`, with the control's argument where it gives one, WEB-11), under a header naming the session's title and project.
- **WEB-284** When a control opens a plugin's page whose tab for the same session, page and argument is already open, the web UI shall bring that tab to the front and draw the page anew instead of opening a second one.
- **WEB-285** If a panel's tab (WEB-97) or a plugin's page (WEB-283) is opened for a session that the web UI server does not have, then the web UI shall say in that tab that there is no such session, as the chat's tab does.
- **WEB-350** While 20 tabs of running sessions (chats, panels' tabs of WEB-97 and plugins' pages' tabs of WEB-283, in any mix) are open in one browser, the web UI shall show each session's new events in its tabs, open a further session's chat, and carry out what the user does in any of these tabs and on the dashboard, none of it waiting for a tab to be closed.
- **WEB-351** If the WebSocket on which a session's tab (its chat, a panel's tab of WEB-97, a plugin's page of WEB-283) gets the session's events (WEB-346) closes with another code than 4404 (WEB-349) or cannot be opened, then the web UI shall, unless the tab has shown that the session has ended (WEB-139), try to open a new one within 5 s of each loss and of each failed try (within 2 min while the tab is in the background, where browsers slow a page's timers down), without the user reloading the tab, and draw the conversation anew from the new one's snapshot, with no event missing or shown twice.
- **WEB-352** If the WebSocket on which a session's tab gets the session's events is closed with the code 4404 (WEB-349), then the web UI shall open no further one for that session and, unless the tab is going on to the session that it has just resumed (WEB-103), say in the tab within 5 s that there is no such session, or close the tab.
- **WEB-84** Every session the web UI starts shall be a chat.
- **WEB-272** When the user opens a session that was started in a terminal (`run.sh` without `--chat`), the web UI shall show in its tab, in place of a conversation, a notice naming `run.sh --attach <id>` to attach a terminal to it, and its stop button.
- **WEB-133** If an agent has no `chat.mjs`, then run.sh shall refuse to start it with `--chat`.
- **WEB-134** If an agent has no `chat.mjs`, then the web UI shall not offer it (it is run with `run.sh` in a terminal).
- **WEB-85** The chat bridge shall drive the same CLI the terminal would, so that settings, hooks, MCP servers, skills, slash commands and the run's conversation are the ones the terminal has, and a run started in one can be resumed in the other.

### Session start-up

- **WEB-86** The web UI shall show the chat from the first moment a session is started.
- **WEB-87** While the image builds and the sandbox boots, the chat shall show what the boot prints.
- **WEB-333** While a message of the user's has not been confirmed by the session's agent (SBX-44) 2 s after it was accepted, the chat shall show `Waiting` under it, and, once the session has ended without that, `Not delivered` (SBX-45).

### Side chats

- **WEB-89** Where the agent's bridge takes side chats, which it says itself, the web UI shall show its **side chats** beside the chat, on its right, or, while the window is narrower than 1200 px, in a tab of their own (WEB-97): questions about the conversation, asked while the agent works on, which the agent never hears of.
- **WEB-90** Each side chat shall be a tab with a conversation of its own, in which the user can ask again or open another.
- **WEB-91** With every side-chat question, the side chat shall be given what the run's conversation said since its last question.
- **WEB-135** A side chat shall change nothing in the run: it only reads the files.
- **WEB-92** Side chats shall be kept with the session and come back with a resumed run.

### Layout and appearance

- **WEB-93** While the window is at least 1200 px wide, the web UI shall show the changed files and the side chats as panels on either side of the chat.
- **WEB-94** When the user drags a panel's edge (or focuses it and uses the arrow keys), the web UI shall resize the panel.
- **WEB-136** When the user double-clicks a panel's edge, the web UI shall restore the panel's first width.
- **WEB-95** When the user clicks the tab on a panel's edge (or focuses the edge and presses Enter), the web UI shall put the panel away.
- **WEB-273** While a panel is put away, the chat's header shall show a button that brings it back.
- **WEB-96** The browser shall remember both panels' widths and visibility.
- **WEB-97** While the window is narrower than 1200 px, when the user clicks the changed files' or the side chats' button in the chat's header, the web UI shall open that panel in a browser tab of its own for the session (`/panel#<id>/<side>`, WEB-11), bringing that tab to the front where it is open already, and leave the chat's tab as it was.
- **WEB-287** The web UI shall show a panel in a tab of its own (WEB-97) across the tab's whole width, whatever the window's width, under a header naming the session's title and project.
- **WEB-288** The session's chat shall show nothing over its conversation and its composer but the menu of the agent's slash commands (WEB-80): a changed file's diff, a narrow window's panels and every plugin's page open in browser tabs of their own (WEB-195, WEB-97, WEB-283).
- **WEB-98** While the light/dark switch in the pages' header is set to **auto** (as it is until the user sets it), the pages shall follow the browser's light or dark setting.
- **WEB-137** When the user sets the switch in a page's header to **day** or **night**, the pages shall keep that one whatever the browser's setting, until the user sets it back to **auto**.
- **WEB-99** At every window width from 360 px up, no page of the web UI shall scroll sideways as a whole (a band of its own may, such as the orchestrators', WEB-170).
- **WEB-100** While the device's main pointer is coarse (a touch screen), Enter in the composer shall start a new line and only the send button shall send.

### Session lifecycle

- **WEB-101** A session shall run until the user ends it: closing its tab, or the whole browser, shall leave it running.
- **WEB-138** When the user clicks a running session, the web UI shall open it again with the whole conversation, up to its last 20,000 events.
- **WEB-102** When the user clicks **Stop** (the red square, on its window and in its tab), the web UI shall remove the session's container and keep it listed among its project's ended sessions, so it can be read and resumed with the play button.
- **WEB-139** When a session has ended, its tab shall say **Session ended**, with its exit status where that is not 0.
- **WEB-103** When a stopped chat is resumed, it shall carry on as it was stopped (WEB-107 aside).
- **WEB-140** When a chat stopped mid-turn or mid-question is resumed, the web UI shall tell its agent so (in a tag its replay leaves out).
- **WEB-141** When a stopped chat is resumed, what was typed or picked before its agent was ready shall still reach it.
- **WEB-104** When the user picks **Close Session** or an offer's option (WEB-294) in the delete dialog of a session, the web UI shall stop the session if it still runs, remove it from the list and close its tabs: its chat, its panels' tabs (WEB-97), its plugins' pages' tabs (WEB-283), the page of a plugin's server and its pull request (the last two only while the page that opened them has not been reloaded).
- **WEB-294** When the user clicks **Delete** (the trash can) of a session, on its window, in the ended sessions list or in its tab's header, whether the session runs or has ended, the web UI shall show the dialog **Delete this session?** with the options **Cancel**, **Close Session** and, for each offer to tidy up (WEB-234) whose `on_delete` names an option label (`option`), a further option with that label, and with no other options.
- **WEB-295** When the user picks **Cancel** in the delete dialog of a session, the web UI shall close the dialog and leave the session, its tabs and every offered item as they were.
- **WEB-296** When the user picks an offer's option in the delete dialog of a session, the web UI shall delete the session (WEB-104) and have that offer's item tidied up (PLG-27) without asking about it again.
- **WEB-297** When the user picks **Close Session** or an offer's option in the delete dialog of a session, the web UI shall ask about each offer whose `on_delete` names no option label in a notice of its own with the answers **Yes** and **No**, and have tidied up (PLG-27) exactly the items answered **Yes**; an offer with an option label that the user did not pick shall not be tidied up.
- **WEB-298** If the web UI cannot fetch the offers to tidy up for a session's delete, then it shall show the delete dialog with **Cancel** and **Close Session** alone.
- **WEB-299** While the delete dialog or any other confirmation or message of the web UI (`<Notices />`) is shown, the web UI shall draw it opaque and in front of everything else on the page, at every viewport width from 320 px, so that none of the page behind it (a chat's header, its title, its status pill, its buttons or their spinners) shows through or overlaps its text or its options.
- **WEB-278** When the user clicks **Stop** (WEB-102) or **Delete** (WEB-294) of a session, on its window, in the ended sessions list or in its tab's header, the web UI shall show a spinner in place of the button's icon and ignore further clicks on that button from then on, while the offers to tidy up are fetched (WEB-234) and the dialog is open included, until the stop or delete has finished, failed or been cancelled in its dialog.
- **WEB-105** When a run is resumed, the web UI shall bring back its branch and, where the run's home copy holds it (WEB-106), the agent's conversation, each run's conversation being keyed to its RUN_ID (by what its agent's CLI has for that: a session's id, a name).
- **WEB-106** An agent's transcript of a run's conversation shall outlive the run's container, in the run's home copy that the agent service keeps (AGS-06).
- **WEB-107** If a run's home copy does not hold the agent's conversation (its agent never came to write it, say), then the resumed run shall start a new conversation on the old branch.

### Development server

- **WEB-118** When `npm run dev` is run in `web` alongside the server, the development server shall serve the pages with hot reload on port 5173 and pass a request for `/api` or `/plugins` (WebSockets included) that SEC-76 does not refuse on to the web UI server at `http://127.0.0.1:8787`.

## Logging

### User output

- **LOG-07** The web UI's own code (`web/src`, `plugins/*/web`, `agents/*/web`) shall write nothing to the browser's console (`console.log`, `console.info`, `console.warn`, `console.error`, `console.debug`), and show the user its errors as notices (`notify()`).
