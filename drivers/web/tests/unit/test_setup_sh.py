"""drivers/web/setup.sh: the Node it downloads is unpacked only where it matches nodejs.org's SHA-256 (SEC-78)."""
import hashlib
import io
import platform
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

SETUP = Path(__file__).parents[2] / "setup.sh"


@pytest.mark.parametrize("matches", [True, False], ids=["matches", "does not match"])
def test_the_node_tarball_is_unpacked_only_where_its_sha_256_matches(tmp_path, matches):
    arch = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
    name = f"node-v22.0.0-{platform.system().lower()}-{arch}"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for tool in ("node", "npm", "npx"):
            data = b"#!/bin/sh\ncase \"$1\" in -p) echo 1 ;; *) echo v22.0.0 ;; esac\n"
            info = tarfile.TarInfo(f"{name}/bin/{tool}")
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    dist, bin_, home = tmp_path / "dist", tmp_path / "bin", tmp_path / "home"
    for d in (dist, bin_, home, tmp_path / "web"):
        d.mkdir()
    (dist / f"{name}.tar.gz").write_bytes(buf.getvalue())
    digest = hashlib.sha256(buf.getvalue() if matches else b"other").hexdigest()
    (dist / "SHASUMS256.txt").write_text(f"{digest}  {name}.tar.gz\n")
    (bin_ / "curl").write_text(f'#!/bin/sh\nfor u; do url=$u; done\ncat "{dist}/${{url##*/}}"\n')
    (bin_ / "curl").chmod(0o755)
    tools = tmp_path / "tools"  # what the hook runs, but no node or npm of this machine
    tools.mkdir()
    for tool in ("sh", "bash", "uname", "tr", "awk", "mktemp", "rm", "mkdir", "cat", "sha256sum", "shasum", "tar",
                 "gzip", "ln", "tail", "printf"):
        if shutil.which(tool):
            (tools / tool).symlink_to(shutil.which(tool))
    path = f"{bin_}:{tools}"
    env = {"HOME": str(home), "SANDBOX": str(tmp_path), "INSTALL_YES": "1", "PATH": path}
    done = subprocess.run(["bash", str(SETUP)], env=env, capture_output=True, text=True, timeout=60)
    assert (home / ".local/node/bin/node").exists() == matches, done.stderr
    if not matches:
        assert done.returncode == 1 and "SHA-256" in done.stderr, done.stderr
