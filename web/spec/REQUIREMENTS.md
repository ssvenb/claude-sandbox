# Requirements of `web`

What the user sees and can do in the browser. What holds of more than one component is in [the root's requirements](../../spec/REQUIREMENTS.md); what stands between the browser and the
services is in [drivers/web](../../drivers/web/spec/REQUIREMENTS.md).

## The pages

- **WEB-11** The dashboard, each session, each page that a plugin has for a session and each settings form shall have an address of its own, at which a reloaded or bookmarked tab shows the same again.
- **WEB-83** When the user opens a session, a sidecar, a plugin's page or an item of a view, the web UI shall show it in a browser tab of its own, and bring that tab to the front where this browser has it open already.
- **WEB-351** If a page loses its connection to the web driver, then it shall try every 5 s to connect again, without a reload, and then show what has happened since, with no event missing or shown twice.
- **WEB-350** While 20 tabs of running sessions are open in one browser, the web UI shall show each session's new events in its tab and do what the user asks for in any of them.
- **WEB-278** While something that the user asked for is under way, its button shall show that and take no further click.
- **LOG-07** If something that the user asked for fails, then the page shall show a notice with the reason, until the user closes it.
- **WEB-98** The pages shall follow the browser's light or dark setting until the user picks **day** or **night**, and then keep to that in this browser.
- **WEB-99** In a window 360 px wide, each function of the web UI shall be there and no page shall scroll sideways as a whole.

## Dashboard

- **WEB-27** The dashboard shall list, under each project of each project group, its running sessions, whichever driver started them, its ended ones that are not deleted, and the items of its view, and, under the project group itself, the sessions of the group's own runs.
- **WEB-32** The dashboard shall show of each session its title (the beginning of its first message), its role, its branch, its status, what its agent said or did last and, where another run started it, which one.
- **WEB-165** The dashboard shall list the running sessions that wait for the user's answer first, then the working, the starting and the idle ones, the newest first within each.
- **WEB-38** The dashboard shall show each item of a project's view (PLG-23), its title a link to its `url`, at the session of its run or its branch, and, where there is none, in the project's own list.
- **WEB-329** If a source of a project's view failed last (POLL-12), then the dashboard shall show at the project which plugin's it is and why, and keep showing what it answered before.
- **WEB-353** When the user clicks an action of an item, a session or a project (ACT-03), the web UI shall ask for its arguments in a form drawn from its schema, where it has any, have it done and show its answer.

## Starting a session

- **WEB-28** When the user sends a first message from the start box, the web UI shall start a run as a chat and open it, with the role and the project, or the project group itself, that are picked there; each pick shall begin with the last one made in this browser.
- **WEB-30** The start box shall offer as the branch a new one, which is the default, and each branch in the project's view, searchable by its name and by the title of the session or the item that it has.
- **WEB-45** When the user clicks **+** at a project or at an item of its view, the start box shall open with that project picked and, for an item, with its branch, where it has one, and the role and the first message of its `start` (PLG-23) or, without one, its title and `url`, which the user can change before sending it.
- **WEB-87** While a session starts, its chat shall show what the image build and the start commands print, as they print it.

## Sessions

- **WEB-75** When the user opens a chat, running or ended, the web UI shall show its whole conversation and then each event as it comes.
- **WEB-76** The chat shall show the user's messages, the agent's answers as they are written, its plan, that it is thinking, and each tool call, which opens to what went in and what came back: an edit as a diff, a command with its output, a subagent with its own calls.
- **WEB-79** When the agent asks the user a question, the chat shall show it as a card with its choices and a field for an answer of the user's own, and hand the agent what the user answers.
- **WEB-82** When the user clicks the chat's interrupt button or presses **Esc**, the web UI shall interrupt the agent and leave the session running.
- **WEB-80** When the user types `/` in the composer, the chat shall offer the slash commands that the agent has.
- **WEB-213** Where the session's agent takes a model or a reasoning effort, the composer shall show the one that the session runs on and offer the others that the agent lists; a pick shall hold from the agent's next turn on, for this session alone.
- **WEB-100** When the user presses Enter in the composer, the web UI shall send the message, or, on a touch screen, start a new line.
- **WEB-333** While a message has not been confirmed by the agent 2 s after it was sent, the chat shall show `Waiting` under it, and, once the session has ended without that (SBX-45), `Not delivered`.
- **WEB-89** Where the session's agent takes side chats, the web UI shall let the user ask questions about the conversation in them while the agent works, which neither the agent nor its conversation gets to know of, and keep them with the run.
- **WEB-272** When the user opens a session that runs in a terminal, the web UI shall show in place of a conversation `run.sh --resume ID`, which attaches a terminal to it, and a stop button.
- **WEB-139** When a session has ended, its page shall say so, with its exit status where that is not 0 and the error message where it has one (SBX-68).
- **WEB-102** When the user clicks **Stop** at a session, the web UI shall have it stopped and list it among the ended ones.
- **WEB-294** When the user clicks **Delete** at a session, the web UI shall ask whether to delete it, in a dialog that shows the items of its run or its branch with their actions, such as one that closes its pull request.
- **WEB-104** When the user confirms that dialog, the web UI shall have the session stopped, if it runs, and deleted, take it off the list and close its tabs; when the user cancels it, nothing shall change.
- **WEB-103** When the user clicks **Resume** at an ended session, or at an item whose run has no running session, the web UI shall resume that run as a chat, which shows the conversation from before.

## Plugins' parts and sidecars

- **WEB-282** The web UI shall show a plugin's part of the pages (PLG-77) for each session whose run has that plugin and for no other, in the chat or on a page of its own, and hand it the session's tool calls, its plugin's actions that name `user`, and its plugin's sidecars.
- **WEB-97** The web UI shall show the plugins' parts and the side chats beside the conversation, and, while the window is narrower than 1200 px, in a tab of their own, never over the conversation.
- **WEB-354** A session's page shall list its sidecars, each with its state (not started, starting, ready, or ended with its exit status), and show the log of each and of the agent's container (SBX-60).
- **WEB-230** When the user opens a sidecar that serves `user`, such as a demo or an editor, the web UI shall have it started where it does not run, say so until it is ready, and then open it, or show why it did not start.
- **WEB-332** The web UI shall open a sidecar under the name that the page was opened by, `localhost` for `127.0.0.1` and `[::1]`; if that is another IP address or a name without names below it, then at the sidecar's port (WEB-331).

## Settings

- **WEB-58** The web UI shall have a form for the settings of this machine, each project group, each project, each agent and each role, and let the user add and delete project groups, projects, roles, agents' profiles and authentications.
- **WEB-51** A settings form shall be drawn from the declarations (SET-30): a switch for each plugin, and for each setting the control of its type, its description and, while it is unset, its default.
- **WEB-54** Each settings form shall have a **JSON** view, in which the user can edit all of it as text.
- **WEB-55** If a save is refused, then the form shall show at each setting at fault what is wrong with it, and keep what the user has entered.
- **WEB-67** If a project to be deleted has sessions, or a project group, a role, a profile or an authentication is named by another setting, then the web UI shall not delete it and name these.
- **WEB-355** When the user deletes a project that has data (DM-01), the web UI shall first say that the data goes too and how large it is, and delete nothing unless the user confirms it.
- **WEB-187** A role's form shall offer for each project group the models and the efforts that the group's agent lists (AGT-74); if the list cannot be had, then it shall say why and leave the saved choice as it is.
- **AUTH-07** For a setting that names an authentication, the form shall offer the names of those whose type the setting takes.
- **AUTH-21** For a field of an authentication that is a file, the form shall take an upload and show whether there is one, its size and when it was put there.
- **AUTH-41** The form of this machine shall show, as text to copy, the commands that register the sandbox at Google and let in each service account (AUTH-37), and have buttons to check an entry (AUTH-44) and to change the signing key (AUTH-45).
- **WEB-335** The form of this machine shall show the version that runs and, as text to copy, the command that updates it (STK-47).

### An agent's sign-in

- **WEB-48** While an agent that a project group uses without an authentication (SET-46) is not signed in, the dashboard shall show a notice naming it, with a button **Sign in**.
- **WEB-72** When the user clicks **Sign in** at an agent, the web UI shall show a dialog with what its image build prints, where it needs one, then the link and the code that the sign-in gives (SBX-57), and a field for a code to be typed in.
- **WEB-73** When the sign-in has ended, the dialog shall say that the agent is signed in, or why it is not.

## Building and developing

- **WEB-289** When the pages are built, the build shall bundle each plugin's part with the packages that the lock file beside it pins; if one cannot be had as pinned, then it shall fail, naming the plugin and the package.
- **WEB-118** When `npm run dev` is run in `web`, the development server shall serve the pages with hot reload on port 5173 and pass requests for `/api`, WebSockets included, on to the web UI at `http://127.0.0.1:8787`.
