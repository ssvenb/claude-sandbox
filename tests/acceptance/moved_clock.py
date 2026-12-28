"""`faketime`, a fixture for the tests that have a process of the sandbox's see time go by."""
import os
import types

import pytest


@pytest.fixture
def faketime(sb):
    """The environment that has a process run under libfaketime (multi-threaded: FAKETIME_LIB, else
    where Debian and Ubuntu put it), its clock offset by what `faketime.set("+41m")` last wrote, read
    again at most once a second (not on every clock call: a multi-threaded run's minters would contend
    for libfaketime's lock on the file). The clock alone moves: files keep the times they have
    (NO_FAKE_STAT), as on a host whose time passes. Without it, uv's Python (CI's) is told
    every file's times moved with the clock, and takes each settings file as changed (USR-05). CI
    installs it, and there it is a failure to lack it; elsewhere the test is skipped."""
    lib = next((p for p in (os.environ.get("FAKETIME_LIB"), "/usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1",
                            "/usr/lib/aarch64-linux-gnu/faketime/libfaketimeMT.so.1") if p and os.path.exists(p)), None)
    if lib is None:
        if os.environ.get("CI"):
            pytest.fail("libfaketime is missing: CI installs it (apt-get install faketime)")
        pytest.skip("no libfaketime: apt-get install faketime, or name it in FAKETIME_LIB")
    file = sb.tmp / "faketime"
    file.write_text("+0\n")
    env = types.SimpleNamespace(env={"LD_PRELOAD": lib, "FAKETIME_TIMESTAMP_FILE": str(file), "FAKETIME_CACHE_DURATION": "1",
                                     "NO_FAKE_STAT": "1"})
    env.set = lambda offset: file.write_text(offset + "\n")
    return env
