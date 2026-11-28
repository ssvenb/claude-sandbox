"""plugins/kvm: the device and the project's briefing."""
import os

import pytest
from support.harness import stage


def test_kvm_briefing_includes_the_projects_own(sb):
    assert "KVM is available" in stage(sb, "kvm").prompt
    assert stage(sb, "kvm", KVM_BRIEFING="Images in /data.").prompt.endswith("\nImages in /data.\n")


@pytest.mark.skipif(not os.path.exists("/dev/kvm"), reason="no /dev/kvm on this host")
@pytest.mark.parametrize("briefing, expected", [
    (None, None), ("Images are in /data.", "Images are in /data."), (["one", "two"], "one\ntwo")])
def test_kvm_passes_the_device_and_the_projects_briefing(sb, briefing, expected):
    if briefing is not None:
        sb.config({"plugins": {"kvm": {"briefing": briefing}}})
    run = sb.plugin("kvm").ok()
    assert run.args[:2] == ["--device", "/dev/kvm"]
    assert run.env["KVM_DEVICE_GID"] == str(os.stat("/dev/kvm").st_gid)
    assert run.env.get("KVM_BRIEFING") == expected


@pytest.mark.skipif(os.path.exists("/dev/kvm"), reason="this host has /dev/kvm")
def test_kvm_needs_the_device(sb):
    sb.plugin("kvm").dies("/dev/kvm not found")
