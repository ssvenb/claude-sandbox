# The driver interface

What a driver, a way to start and follow runs, is written against, and where a run is put together: its configuration read, its plan worked out, its host stages run, its jobs answered.
A driver uses this and nothing beneath it: it reads no manifest and runs no plugin's or agent's code itself. Its module docstring ([host/\_\_init\_\_.py](host/__init__.py)) lists the parts.

## The settings

They lie in `~/.config/claude-sandbox` (another directory: `SANDBOX_SETTINGS_DIR`, handed to `./install.sh`), JSON each. A setting belongs in the file of its scope alone: in another it is refused, with the file it belongs in.

| File | Scope | What it holds |
|---|---|---|
| `settings.json` | system | the project groups there are (`groups`); what concerns every sandbox; under `agents.<agent>.profiles` what an agent runs with, a profile each: its token, `agentVersion` |
| `groups/<group>.json` | group | what the group's projects share: which agent runs (`agent`), with which profile (`agentProfile`; none without one), the leading part of each run's branch (`branchPrefix`) |
| `roles.json` | role | a role by its name: `label`, `description`, `briefing`, `demo`, `triggers`, and under `groupSettings.<group>` what it sets for a group: `model`, `effort`, `targetBranch`, `orchestrates` |
| `projects/<name>.json` | project | its `group` (required), its `repo` (a git URL), `roleTargetBranch`, and everything else |
| `auth.json`, `auth-files/` | | the authentications, by a name of yours, which a setting then names; read by you alone (mode 600) |

A plugin's settings stand under `plugins.<plugin>` and an agent's under `agents.<agent>`, each in the file of the scope that its manifest gives it; `plugins.<plugin>.enabled` switches a plugin on, but
one that runs by its settings. A run takes its project's file, its group's, its role's part for that group and the system's. Nothing of your shell or an `.env` file sets one; `run.sh --set NAME=VALUE` does, for one run.

```bash
cd ~/.config/claude-sandbox && mkdir -p groups projects
echo '{"groups": ["work"], "agents": {"<agent>": {"profiles": [{"name": "team", "auth": "team-token"}]}}}' > settings.json
echo '{"agent": "<agent>", "agentProfile": "team", "branchPrefix": "work"}' > groups/work.json
echo '{"coder": {"briefing": "Open a pull request.", "groupSettings": {"work": {"effort": "high"}}}}' > roles.json
echo '{"group": "work", "repo": "https://github.com/me/my-repo", "plugins": {"<plugin>": {"enabled": true}}}' > projects/my-repo.json
```

The sandbox's own settings are declared in [host/kernel.json](host/kernel.json), each with its description. A resumed run keeps the agent, the profile, the model and the effort it started with.

## A driver

A directory under `drivers/` with a `driver.json`, whose fields [host/installer.py](host/installer.py) checks: its `flags` for `./install.sh`, its `launchers` (commands linked into `~/.local/bin`) and its `containers`
in the stack; `setup.sh`, where it has one, is its install hook. `./install.sh --skip DRIVER` leaves one out.
