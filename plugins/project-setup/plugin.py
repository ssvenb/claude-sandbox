"""project-setup's host side: read what the target repo needs from the project config and validate
it before the image is built, so a typo fails here rather than half-way through the build or the boot.

  { "plugins": { "project-setup": {
      "node":  "22",
      "tools": ["python-pip", "chromium"],
      "apt":   ["ripgrep"], "npm": ["pnpm@9"], "pip": ["uv"],
      "setup": ["uv sync", "npm ci --prefix web"]
  } } }

Tools and packages are build args (install.sh installs them during `docker build`, the tools before every other
plugin's install and the rest after them: install-first.sh, install-last.sh; changing a list rebuilds from its layer on). Setup commands run at boot as the unprivileged agent user in the
provisioned /workspace (agent-init.sh): project-supplied shell never runs as root.
"""
import json
import re

from common.host import say, warn

TOOLS = ("python-pip", "terraform", "ruff", "chromium", "playwright")
NODE = re.compile(r"[0-9]+([.][0-9]+[.][0-9]+)?")
# A package name, not a shell command: install.sh expands the lists unquoted, so anything that could
# smuggle in a second word is rejected. Covers the punctuation real specifiers use (pnpm@9,
# ruff==0.6.*, git+https://…).
PACKAGE = re.compile(r"[A-Za-z0-9@._+:/~^=<>*-]+")
RUNS_NODE = re.compile(r"(^|[\s;&|(])(node|npm|npx|pnpm|yarn|corepack)($|[\s;&|)])", re.M)


def register(api):
    api.on_start(start)


def start(run):
    file = run.env.get("PROJECT_CONFIG_FILE", "")
    section = '.plugins["project-setup"]'

    # The image has no Node of the project's unless it names one: a major or an exact release, which
    # install.sh fetches from nodejs.org. Unset, the agent's shell has no node, npm or npx at all.
    node = run.config(".node")
    if node is not None:
        if not isinstance(node, str) or not NODE.fullmatch(node):
            run.die(f"{section}.node in '{file}' must be a Node major (\"22\") or release (\"22.13.0\").")
        run.pass_build_arg("BUILD_NODE", node)

    # Unset "tools" is every recipe. Always passed: the Dockerfile's default is none, so the image of a
    # project with project-setup off has none.
    tools = run.config(".tools", list(TOOLS))
    if not isinstance(tools, list) or not all(isinstance(t, str) and t in TOOLS for t in tools):
        run.die(f"{section}.tools in '{file}' must list only: {' '.join(TOOLS)}.")
    run.pass_build_arg("BUILD_TOOLS", " ".join(tools))

    for key in ("apt", "npm", "pip"):
        packages = run.config(f".{key}", [])
        if not isinstance(packages, list) or not all(isinstance(p, str) and PACKAGE.fullmatch(p) for p in packages):
            run.die(f"{section}.{key} in '{file}' must be an array of package names (no spaces or shell metacharacters).")
        if packages:
            run.pass_build_arg(f"BUILD_TOOLS_{key.upper()}", " ".join(packages))
        # npm packages install with the project's npm, so they need its Node.
        if key == "npm" and packages and node is None:
            run.die(f"{section}.npm in '{file}' needs a Node to install with: set {section}.node too.")

    # Setup commands are shell, so JSON's own "a list of strings" is all the validation there is. They
    # cross over as JSON and are run one at a time by agent-init.sh.
    setup = run.config(".setup", [])
    if not isinstance(setup, list) or not all(isinstance(c, str) for c in setup):
        run.die(f"{section}.setup in '{file}' must be an array of strings.")
    if setup:
        run.pass_value("PROJECT_SETUP", json.dumps(setup, ensure_ascii=False, separators=(",", ":")))
        say(f"📦 project-setup: {len(setup)} setup command(s)")
        # Without .node the image has no node, npm or npx of the project's, so a command calling one
        # fails at every boot (#160). A warning, not an error: apt or pip may bring a Node of their own.
        if node is None and any(RUNS_NODE.search(c) for c in setup):
            warn("project-setup", f"a setup command in '{file}' runs Node, npm or the like, but the image has "
                 f"no Node: set {section}.node (\"22\").")
