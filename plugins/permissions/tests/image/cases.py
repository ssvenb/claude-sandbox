"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
from support.image import boot

TOOLS = ["sudo"]  # on the agent's PATH, or there


def test_permissions_are_off_until_allowed(image):
    b = boot(image, "permissions", 'sudo -n true 2>/dev/null || echo refused\necho "${NPM_CONFIG_PREFIX-unset}"')
    assert b.out.splitlines() == ["refused", "unset"]


def test_permissions_allow_only_the_chosen_tools(image):
    probe = ("sudo -n apt-get --version >/dev/null && echo apt\n"
             "sudo -n chown node /usr/local/lib/sandbox/interfaces/plugin/container/plugins.sh && echo chown\n"
             'sudo -n true 2>/dev/null || echo refused\necho "$NPM_CONFIG_PREFIX"')
    b = boot(image, "permissions", probe, PERMISSIONS_TOOLS="apt chown", PERMISSIONS_HOME_INSTALLS="1")
    assert b.out.splitlines() == ["apt", "chown", "refused", "/home/node/.npm-global"]
    assert "`sudo` for these only: /usr/bin/apt, /usr/bin/apt-get, /usr/bin/dpkg, " in b.briefing


def test_permissions_full_sudo(image):
    b = boot(image, "permissions", "sudo -n id -u", PERMISSIONS_SUDO="1")
    assert b.out.strip() == "0" and "for any command" in b.briefing
