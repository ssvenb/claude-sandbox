"""permissions' host side: the tools the agent may sudo, from .plugins.permissions.tools. A build
arg, so install.sh builds in the ones the image lacks, and a value, so root-init.sh writes their
sudoers. Settings stay on the host unless passed: the switches too, for root-init.sh and
agent-init.sh. None of it is a boundary (PERM-10)."""
TOOLS = ("apt", "npm", "pip", "chown", "mount", "network", "tcpdump", "strace")


def register(api):
    api.on_start(start)


def start(run):
    run.pass_env("PERMISSIONS_SUDO", "PERMISSIONS_HOME_INSTALLS")
    tools = run.config(".tools", [])
    if not isinstance(tools, list) or not all(isinstance(t, str) and t in TOOLS for t in tools):
        run.die(f".plugins.permissions.tools in '{run.env.get('PROJECT_CONFIG_FILE', '')}' must list only: {' '.join(TOOLS)}.")
    tools = " ".join(sorted(set(tools)))
    if tools:
        run.pass_build_arg("PERMISSIONS_TOOLS", tools)
        run.pass_value("PERMISSIONS_TOOLS", tools)
