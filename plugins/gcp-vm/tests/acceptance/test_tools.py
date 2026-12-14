"""The agent's gcp-vm tools, `start` and `status` (REQUIREMENTS.md › Plugins › gcp-vm › VM and agent
tools), on the run's broker and the stand-in Compute Engine; and what the container's agent stage
gives the agent (VM-56)."""
import re
import time

from support.harness import load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
NAME = "sandbox-vm-abc123"


def test_VM_52_the_agent_has_a_start_and_a_status_tool(gcp, mcp):
    """VM-52"""
    gcp.start()
    assert gcp.agent_init().out.strip().splitlines()[-1].find('"gcp-vm"') >= 0
    assert [t["name"] for t in mcp().send("tools/list")["tools"]] == ["start", "status"]


def test_VM_53_VM_54_start_runs_vm_up_in_the_background_and_status_follows_it(gcp, mcp):
    """VM-53: start with no VM runs `vm up` in the background and returns at once, saying the VM is
    starting; VM-54: status says it is starting (with the seconds so far), then that it is up (what
    `vm status` says of it)."""
    gcp.start()
    gcp.gce.new_status = "PROVISIONING"
    agent = mcp()
    assert "no vm" in agent.call("status")[0].lower()
    began = time.monotonic()
    text, failed = agent.call("start")
    assert time.monotonic() - began < 10 and not failed and "starting" in text.lower()
    assert gcp.until(lambda: gcp.gce.instances, 30), "start ran no `vm up`"
    text, failed = agent.call("status")
    assert not failed and "starting" in text.lower() and re.search(r"\d+ ?s", text), text
    gcp.gce.instances[NAME]["status"] = "RUNNING"
    text, failed = agent.until("status", lambda t: "up" in t.lower() and "starting" not in t.lower())
    assert not failed and NAME in text and fake.ZONE in text, text


def test_VM_109_start_while_a_start_runs_or_the_vm_is_up_starts_nothing(gcp, mcp):
    """VM-109"""
    gcp.start()
    gcp.gce.new_status = "PROVISIONING"
    agent = mcp()
    agent.call("start")
    assert gcp.until(lambda: gcp.gce.instances, 30)
    text, failed = agent.call("start")
    assert not failed and "starting" in text.lower()
    gcp.gce.instances[NAME]["status"] = "RUNNING"
    agent.until("status", lambda t: "starting" not in t.lower())
    text, failed = agent.call("start")
    assert not failed and " up" in text.lower() and "starting" not in text.lower(), text
    time.sleep(1)
    assert len(gcp.gce.inserts()) == 1


def test_VM_127_start_and_status_with_no_broker_answering_say_so_and_start_nothing(gcp, mcp, short_tmp):
    """VM-127"""
    gcp.start()
    agent = mcp(sock=short_tmp / "none.sock")
    for tool in ("start", "status"):
        text, failed = agent.call(tool)
        assert failed and "broker" in text.lower(), (tool, text)
    time.sleep(1)
    assert gcp.gce.inserts() == [] and not (short_tmp / "mcp-state" / "pid").exists()


def test_VM_54_status_says_why_the_last_start_failed(gcp, mcp):
    """VM-54: why the last start failed (Google's refusal)."""
    gcp.start()
    gcp.gce.refuse_insert = (403, "forbidden", "Required 'compute.instances.create' permission for 'projects/p'")
    agent = mcp()
    agent.call("start")
    text, failed = agent.until("status", lambda t: "fail" in t.lower())
    assert "Required 'compute.instances.create' permission" in text, text


def test_VM_66_after_a_start_without_quota_status_says_when_there_is_room(gcp, mcp):
    """VM-66: no room: call status again in about a minute; room again: call start again."""
    gcp.start()
    gcp.gce.regional["N2_CPUS"] = [24, 24]
    agent = mcp()
    agent.call("start")
    text, failed = agent.until("status", lambda t: "fail" in t.lower())
    assert "N2_CPUS" in text and "status again" in text and "minute" in text, text
    assert "vm quota" not in text
    gcp.gce.regional["N2_CPUS"] = [0, 24]
    text, failed = agent.call("status")
    assert not failed and "start again" in text, text
    assert gcp.gce.inserts() == []


def test_VM_110_after_no_zone_had_room_status_says_to_start_again_in_a_few_minutes(gcp, mcp):
    """VM-110"""
    gcp.start()
    gcp.gce.full_zones = {f"{fake.REGION}-a", f"{fake.REGION}-b", f"{fake.REGION}-c"}
    agent = mcp()
    agent.call("start")
    text, failed = agent.until("status", lambda t: "fail" in t.lower())
    assert "start again in a few minutes" in text, text


def test_VM_56_VM_57_the_tools_describe_the_vm_and_the_briefing_does_not(gcp, mcp):
    """VM-56: what the VM is, how it is reached and how long it lives, in both tools' descriptions, not
    in the agent's briefing; VM-57: the project's briefing added to both."""
    gcp.start()
    booted = gcp.agent_init()
    assert booted.code == 0 and booted.prompt == ""
    tools = mcp(GCP_VM_MACHINE_TYPE="n2-standard-8", GCP_VM_BRIEFING="The image is gs://b/win.qcow2.").send("tools/list")["tools"]
    for tool in tools:
        text = tool["description"]
        assert "n2-standard-8" in text and "`ssh vm`" in text and "5 minutes" in text and "5 hours" in text, text
        assert "The image is gs://b/win.qcow2." in text
    plain = mcp().send("tools/list")["tools"]
    assert all("gs://b/win.qcow2" not in t["description"] for t in plain)
