#!/usr/bin/env python3
"""The boot half of ASM-89: a Debian 13 cloud image downloaded by a client in the agent's stand-in and streamed through the plugin's process into the volume of the registered container; the seed's vendor-data is the broker's
(user, key, host key), the agent's own user-data beside it; an SSH login with strict host key checking. A stream whose sum is not the one asked for ends before the image is looked at.

    probe.py [URL]"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kvm-host"))
from debian import Guest, image  # noqa: E402
from host import SLOW, Run, clock, docker, done, environment, say, until, verdict  # noqa: E402

URL = sys.argv[1] if len(sys.argv) > 1 else "file:///base/debian.qcow2"
AGENTS = "#cloud-config\nwrite_files:\n  - {path: /etc/of-the-agent, content: 'the agent was here'}\nruncmd:\n  - [touch, /run/agents-runcmd]\n"

environment()
run, guests = Run(62), []
try:
    image(run)
    g = Guest(run, 3, image="stream", user_data=AGENTS)
    guests.append(g)
    until(lambda: "listening" in docker("logs", g.name)[1], 30 * SLOW)
    sum_ = docker("exec", g.agent, "sh", "-c", "sha256sum /base/debian.qcow2 | cut -c1-64")[1]
    say("sent:", said := g.send(URL, sum_))
    last = clock()
    if not verdict(f'"sha256": "{sum_}", "ok": true' in said, "the image arrived unchanged"):
        raise SystemExit(1)
    up = g.login(clock() - g.began + 120 * SLOW)
    took = clock() - last
    say(*[e for e in g.events() if e["what"] in ("received", "checked")])
    if not verdict(up, f"SSH login, strict host key checking, {took:.1f} s after the last byte"):
        g.why()
    verdict(took <= 120, "within 120 s") if SLOW == 1 else say(f"      (within 120 s: {'yes' if up and took <= 120 else 'NO'}; no verdict, as this machine is slower than a host: LAB_SLOW={SLOW:g})")
    said = g.ssh("cloud-init status --wait; id; cat /etc/of-the-agent; echo; ls /run/agents-runcmd; cat /etc/ssh/ssh_host_ed25519_key.pub; systemd-detect-virt", 600 * SLOW)[1]
    say(said)
    verdict("the agent was here" in said and "/run/agents-runcmd" in said, "the agent's user-data beside it was applied")
    verdict(g.host_pub.split()[1] in said, "the VM's host key is the one the broker made")
    g.put("/tmp/known", "vm ssh-ed25519 " + "AAAAC3NzaC1lZDI1NTE5AAAAI" + "B" * 43 + "\n")
    code, said = g.ssh("true")
    verdict(code != 0 and re.search("[Hh]ost key", said) is not None, f"control: another host key is refused: {said.splitlines()[-1:]}")
    w = Guest(run, 4, image="stream")
    guests.append(w)
    until(lambda: "listening" in docker("logs", w.name)[1], 30 * SLOW)
    said = w.send("/guest/vmlinuz", "0" * 64)
    state = until(lambda: docker("inspect", "-f", "{{.State.Status}}", w.name)[1] == "exited", 30 * SLOW)
    log = docker("logs", w.name)[1]
    verdict(state and "REFUSED sha256" in log and "checked" not in log, f"control: a wrong sum ends it before anything looks into the file: {json.dumps(log.splitlines()[-1])}")
finally:
    run.forget()
verdict(all([g.gone() for g in guests]), "nothing is left")
done()
