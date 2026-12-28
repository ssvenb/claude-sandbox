# Stand-ins for tests

What the tests of a component take in place of a plugin, an agent or a driver that it is not built on (REQUIREMENTS.md, CMP-12). Nothing of the
product reads them. Each is written against its interface as a real one is, and small: a test that needs more of a manifest writes its own
(`fake_plugins` of the root's `conftest.py`), and one that needs a real component belongs to that component or lies in `tests/real/`.

| Stand-in | What it declares and does |
|---|---|
| `plugins/a-plugin` | settings of each scope (`careful`, `command`, `port`, `names` of a project; `groupNote` of a group; `roleNote` of a role; `certificates` of the system, with its variable `A_PLUGIN_DIR` and a host file); a polling source `things`, its events, an action and an operation; a timed credential; a page with a button, a command and a server; a container of its own (`start_process`) where its `port` is set; both container stages and a tool |
| `plugins/a-token-provider` | tokens of the type `a-token`, for a run by its role's `tokens`, for the project's view by its group's `groupTokens`; switched on by its settings |
| `plugins/another-plugin` | a second plugin, with a switch and nothing else |
| `agents/an-agent` | models and efforts (`takes`, `models`), a sign-in (`signIn`, `signedIn`), a chat bridge, an authentication type, a home that is copied, settings of the system and of a profile |
| `agents/another-agent` | a second agent: a terminal alone, no model, no sign-in |
| `drivers/a-driver` | a flag, a launcher and a container (`containers`) |
| `drivers/a-published-driver` | a driver that is published: three containers, of which one is the driver's, one a server of an image of its own and one the sign-in, on networks of their own, and the flags by which it is told how it is reached |

A test has them with `sb.roots(STUBS / "plugins", STUBS / "agents")` in its own process and `sb.own_checkout(...)` for processes of their own; `STUBS`, `A_PLUGIN`,
`A_PROVIDER`, `ANOTHER_PLUGIN`, `AN_AGENT`, `ANOTHER_AGENT` and `A_DRIVER` are in `support/standins.py`.
