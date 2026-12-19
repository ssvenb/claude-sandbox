"""Acceptance tests of REQUIREMENTS.md › Logging as the gcp-vm plugin does it: the broker's log
`broker.log` (VM-106, the run's entry in the plugin data service) in LOG-10's format with LOG-12's
levels (LOG-15), a VM's creation and deletion on one info line each naming the VM, its zone and the run
(LOG-23), its creation's line giving how long it took in seconds (LOG-26). The VM is deleted as VM-79
has it: five idle minutes on the broker's clock (gcp.later), seen within a beat or two."""
import re

NAME = "sandbox-vm-abc123"  # conftest.py's: the run abc123's VM

STAMPED = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d) (ERROR|WARNING|INFO|DEBUG) ([a-z][\w .-]*): (.*)$")
RUN_ID = "abc123"
BEAT = 25  # seconds: past the idle watch's beat (10 s) and a login


def logged(gcp) -> str:
    text = gcp.entries().get("broker.log") or ""
    return text if isinstance(text, str) else str(text)


def test_LOG_15_LOG_23_LOG_26_the_broker_logs_a_vms_creation_and_deletion_in_broker_log(gcp):
    """LOG-15: each line of broker.log is `TIMESTAMP LEVEL COMPONENT: MESSAGE` (LOG-10), none at debug
    without CLAUDE_SANDBOX_LOG=debug (LOG-12). LOG-23: creating the VM and deleting it, one info line
    each naming the VM, its zone and the run's id; LOG-26: the creation's line gives how long it took,
    in seconds."""
    gcp.start()
    done = gcp.vm("up")
    assert done.returncode == 0, done.stderr
    [zone] = gcp.gce.inserts()
    assert NAME in gcp.gce.instances
    gcp.probe(0)
    gcp.later(301)
    assert gcp.until(lambda: gcp.gce.instances == {}, BEAT), "VM-79: not deleted after 5 idle minutes"
    assert gcp.until(lambda: len([line for line in logged(gcp).splitlines() if NAME in line]) >= 2, 10), logged(gcp)
    text = logged(gcp)
    lines = text.splitlines()
    stray = [line for line in lines if not STAMPED.match(line)]
    assert not stray, "LOG-15: broker.log lines not `TIMESTAMP LEVEL COMPONENT: MESSAGE`:\n" + "\n".join(stray)
    parsed = [STAMPED.match(line).groups() for line in lines]
    assert not [p for p in parsed if p[1] == "DEBUG"], f"LOG-15, LOG-12: debug lines with debug off:\n{text}"
    about = [p for p in parsed if p[1] == "INFO" and NAME in p[3] and zone in p[3] and RUN_ID in p[3]]
    created = [p for p in about if "creat" in p[3].lower()]
    deleted = [p for p in about if "delet" in p[3].lower()]
    assert len(created) == 1, f"LOG-23: not one info line of the VM's creation naming {NAME}, {zone}, {RUN_ID}:\n{text}"
    assert len(deleted) == 1, f"LOG-23: not one info line of the VM's deletion naming {NAME}, {zone}, {RUN_ID}:\n{text}"
    assert re.search(r"\d+(\.\d+)? ?s\b", created[0][3]), f"LOG-26: the creation's line gives no seconds: {created[0][3]}"
