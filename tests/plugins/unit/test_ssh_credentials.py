"""plugins/ssh-credentials: the key, its config and known hosts, on the host and in the container."""
import stat

import pytest
from support.harness import stage


def test_ssh_credentials_writes_a_private_key_and_config(sb):
    run = stage(sb, "ssh-credentials", SSH_PRIVATE_KEY="-----BEGIN KEY-----\nbody\n-----END KEY-----",
                SSH_HOST_PATTERN="box-*", SSH_HOST_USER="ops", SSH_HOST_SUFFIX="mesh.internal")
    ssh = sb.home / ".ssh"
    assert (ssh / "sandbox_key").read_text() == "-----BEGIN KEY-----\nbody\n-----END KEY-----\n"
    for path, mode in ((ssh, 0o700), (ssh / "sandbox_key", 0o600), (ssh / "config", 0o600)):
        assert stat.S_IMODE(path.stat().st_mode) == mode, path
    assert (ssh / "config").read_text() == (
        "Host box-*\n    HostName %h.mesh.internal\n    User ops\n    IdentityFile ~/.ssh/sandbox_key\n"
        "    IdentitiesOnly yes\n    StrictHostKeyChecking accept-new\n")
    assert run.prompt == ("An SSH key for box-* is installed at ~/.ssh/sandbox_key and wired up in "
                          "~/.ssh/config, logging in as ops.\n")


def test_ssh_known_hosts_switch_on_strict_checking(sb):
    stage(sb, "ssh-credentials", SSH_PRIVATE_KEY="k", SSH_KNOWN_HOSTS="box ssh-ed25519 AAAA")
    assert (sb.home / ".ssh/known_hosts").read_text() == "box ssh-ed25519 AAAA\n"
    config = (sb.home / ".ssh/config").read_text()
    assert config.startswith("Host *\n") and "StrictHostKeyChecking yes" in config


# --- ssh-credentials -----------------------------------------------------------------------

KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaA==\n-----END OPENSSH PRIVATE KEY-----\n"


@pytest.mark.parametrize("content, message", [
    (None, "has no private key yet"),
    ("ssh-ed25519 AAAA user@host\n", "does not look like a private key"),
    ("-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\n", "passphrase-protected"),
])
def test_ssh_credentials_validates_the_key(sb, content, message):
    key = sb.tmp / "key"
    if content is not None:
        key.write_text(content)
    sb.plugin("ssh-credentials", SSH_PRIVATE_KEY_FILE=key).dies(message)


def test_ssh_credentials_passes_the_key_config_and_known_hosts(sb):
    (sb.tmp / "key").write_text(KEY)
    (sb.tmp / "known").write_text("host ssh-ed25519 AAAA\n")
    run = sb.plugin("ssh-credentials", SSH_PRIVATE_KEY_FILE=sb.tmp / "key", SSH_HOST_PATTERN="box-*",
                    SSH_HOST_USER="ops", SSH_KNOWN_HOSTS_FILE=sb.tmp / "known").ok()
    assert run.env == {"SSH_PRIVATE_KEY": KEY.rstrip("\n"), "SSH_HOST_PATTERN": "box-*",
                       "SSH_HOST_USER": "ops", "SSH_KNOWN_HOSTS": "host ssh-ed25519 AAAA"}
    sb.plugin("ssh-credentials", SSH_PRIVATE_KEY_FILE=sb.tmp / "key",
              SSH_KNOWN_HOSTS_FILE=sb.tmp / "nope").dies("the known_hosts file of authentication")
