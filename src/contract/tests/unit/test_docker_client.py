"""src/contract/host/bin/docker (#154): the broker's client. Its .dockerignore, as it packs a build
context; which docker it is without a broker. (Through a broker: src/broker/tests/integration.)"""
import importlib.machinery
import importlib.util
import io
import os
import tarfile

import pytest
from support.harness import REPO

CLIENT = REPO / "src/contract/host/bin/docker"
loader = importlib.machinery.SourceFileLoader("docker_client", str(CLIENT))
spec = importlib.util.spec_from_loader("docker_client", loader)
client = importlib.util.module_from_spec(spec)
loader.exec_module(client)


@pytest.mark.parametrize("path, out", [
    ("web/src/main.tsx", True), ("web", True), ("webx", False), (".git/config", True), (".env", True),
    (".env.local", True), ("src/.env", False), ("plugins/x/tests/unit/t.py", True), ("plugins/x/host.sh", False),
    ("a/b/key.private-key.pem", True), ("key.private-key.pem", True), ("__pycache__/m.pyc", True),
    ("src/__pycache__/m.pyc", False),  # anchored at the root, as docker has it
    ("Dockerfile", False),
])
def test_the_repos_own_dockerignore_leaves_out_what_docker_would(path, out):
    rules = client.ignore_rules((REPO / ".dockerignore").read_text())
    assert client.ignored(path, rules) is out


def test_the_last_matching_pattern_wins_and_a_negation_brings_a_file_back():
    rules = client.ignore_rules("docs/\n!docs/keep.md\n# a comment\n\n/top\n")
    assert client.ignored("docs/a.md", rules) and not client.ignored("docs/keep.md", rules)
    assert client.ignored("top", rules) and not client.ignored("x/top", rules)


def test_pack_follows_dockerignore_keeps_links_as_links_and_always_sends_the_dockerfile(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    (tmp_path / ".dockerignore").write_text("Dockerfile\n.dockerignore\ndocs/\n!docs/keep.md\n")
    (tmp_path / "docs/a.md").write_text("a")
    (tmp_path / "docs/keep.md").write_text("k")
    (tmp_path / "shadow").symlink_to("/etc/shadow")
    out = io.BytesIO()
    client.pack(str(tmp_path), out)
    with tarfile.open(fileobj=io.BytesIO(out.getvalue())) as tar:
        members = {m.name: m for m in tar.getmembers()}
    assert set(members) == {"Dockerfile", ".dockerignore", "docs/keep.md", "shadow"}
    assert members["shadow"].issym()


def test_without_a_broker_root_and_an_empty_setting_use_dockers_own(tmp_path, monkeypatch):
    sock = tmp_path / "s"
    assert client.broker_socket({"CLAUDE_SANDBOX_BROKER": ""}) is None
    assert client.broker_socket({"CLAUDE_SANDBOX_BROKER": str(sock)}) is None  # not there
    import socket
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(sock))
    try:
        assert client.broker_socket({"CLAUDE_SANDBOX_BROKER": str(sock)}) == str(sock)
        monkeypatch.setattr(os, "getuid", lambda: 0)
        assert client.broker_socket({"CLAUDE_SANDBOX_BROKER": str(sock)}) is None  # root has Docker itself
    finally:
        s.close()


def test_the_real_docker_is_the_next_one_on_the_path_never_this_one(tmp_path):
    (tmp_path / "docker").write_text("#!/bin/sh\n")
    (tmp_path / "docker").chmod(0o755)
    assert client.real_docker({"PATH": f"{CLIENT.parent}:{tmp_path}"}) == str(tmp_path / "docker")
    assert client.real_docker({"PATH": str(CLIENT.parent)}) is None


def test_the_context_is_a_tar_docker_takes_for_one_with_no_pax_header_first(tmp_path):
    """`docker build -` tells a tar from a Dockerfile by its first header: a PAX one (Python's
    default, for a file's sub-second mtime) made it parse the archive as the Dockerfile."""
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    os.utime(tmp_path / "Dockerfile", (1.5, 1.5))
    out = io.BytesIO()
    client.pack(str(tmp_path), out)
    header = out.getvalue()[:512]
    assert header[156:157] not in (b"x", b"g") and header[257:262] == b"ustar"
