#!/usr/bin/env python3
"""A stand-in for OpenSSH's `ssh` client, for the VM's host-key checks (SEC-70..72) without a VM.

Run as `ssh` (the broker's logins; conftest.py puts it first on the broker's PATH), it decides as
OpenSSH would whether it trusts the host key the "VM" presents, from the options its command line
(`-o`, `-p`, `-F`) and the configuration files (`~/.ssh/config`, its `Include`s) give it:

  - StrictHostKeyChecking no/off/false: any key is taken (the check is off);
  - else the key is taken where a line of the known-hosts files (UserKnownHostsFile,
    GlobalKnownHostsFile) or of KnownHostsCommand's output names the host (HostKeyAlias, else the
    host; `[host]:port` off port 22) with that key;
  - a line naming the host with another key: refused ("Host key verification failed.");
  - no line naming the host: refused, but with accept-new, taken (and added to the first known-hosts
    file, as OpenSSH does).

The key the VM presents is $FAKE_SSH_DIR/presented ("ssh-ed25519 AAAA…"). A login that is taken
writes a JSON line to $FAKE_SSH_DIR/logins ({"t": time, "user", "host", "command"}) and prints
$FAKE_SSH_DIR/probe (default "0") for a command that counts processes (one naming cgroup.procs),
nothing for another; a refused one writes {"refused": why} there and exits 255. While
$FAKE_SSH_DIR/down exists, no login is taken (the VM's SSH does not answer).

`decide(host, port, options, home, env)` is the same decision for a test to ask (the agent's `ssh gcp`).
"""
from __future__ import annotations

import base64
import fnmatch
import glob
import hashlib
import hmac
import json
import os
import shlex
import subprocess
import sys
import time

WITH_ARG = set("BbcDEeFIiJLlmOoPpQRSWw")


def parse_argv(argv: list[str]) -> tuple[dict, str, str, list[str]]:
    """ssh's command line: its -o options (first wins, keys lower-case), the user, the host, the command."""
    options: dict[str, str] = {}
    user, i = "", 0
    while i < len(argv) and argv[i].startswith("-") and argv[i] != "--":
        flag = argv[i]
        letters = flag[1:]
        for j, letter in enumerate(letters):
            if letter in WITH_ARG:
                value = letters[j + 1:] or (argv[i + 1] if i + 1 < len(argv) else "")
                if not letters[j + 1:]:
                    i += 1
                if letter == "o":
                    key, _, val = value.replace("=", " ", 1).partition(" ")
                    options.setdefault(key.strip().lower(), val.strip())
                elif letter == "p":
                    options.setdefault("port", value)
                elif letter == "l":
                    user = value
                elif letter == "F":
                    options.setdefault("-f", value)
                break
        i += 1
    if i < len(argv) and argv[i] == "--":
        i += 1
    dest = argv[i] if i < len(argv) else ""
    if dest.startswith("ssh://"):
        dest = dest[len("ssh://"):]
    if "@" in dest:
        user, dest = dest.rsplit("@", 1)
    return options, user, dest, argv[i + 1:]


def read_config(path: str, host: str, options: dict, home: str, seen: set | None = None) -> None:
    """The options of an ssh_config file for host, first obtained value wins, Include followed."""
    seen = seen if seen is not None else set()
    path = os.path.expanduser(path.replace("~", home, 1) if path.startswith("~") else path)
    if path in seen or not os.path.isfile(path):
        return
    seen.add(path)
    applies = True
    for raw in open(path, encoding="utf-8", errors="replace"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.replace("=", " ", 1).partition(" ")
        key, value = key.lower(), value.strip().strip('"')
        if key == "host":
            applies = matches(host, value.split())
            continue
        if key == "match":
            applies = value.lower().strip() == "all"
            continue
        if not applies:
            continue
        if key == "include":
            for pattern in shlex.split(value):
                pattern = pattern.replace("~", home, 1) if pattern.startswith("~") else pattern
                if not os.path.isabs(pattern):
                    pattern = os.path.join(home, ".ssh", pattern)
                for found in sorted(glob.glob(pattern)):
                    read_config(found, host, options, home, seen)
            continue
        options.setdefault(key, value)


def matches(name: str, patterns: list[str]) -> bool:
    """ssh's pattern lists: wildcards, `!` negation, and hashed known-hosts names (|1|salt|hash)."""
    hit = False
    for p in patterns:
        negate = p.startswith("!")
        p = p[1:] if negate else p
        if p.startswith("|1|"):
            try:
                salt, digest = (base64.b64decode(x) for x in p[3:].split("|", 1))
            except ValueError:
                continue
            ok = hmac.compare_digest(hmac.new(salt, name.encode(), hashlib.sha1).digest(), digest)
        else:
            ok = fnmatch.fnmatchcase(name, p)
        if ok and negate:
            return False
        hit = hit or ok
    return hit


def expand(text: str, host: str, port: str, user: str, home: str) -> str:
    for token, value in (("%%", "\0"), ("%H", host), ("%h", host), ("%n", host), ("%p", port), ("%r", user),
                         ("%u", os.environ.get("USER", "")), ("%d", home), ("%k", host)):
        text = text.replace(token, value)
    text = text.replace("\0", "%")
    return home + text[1:] if text.startswith("~") else text


def known_lines(options: dict, host: str, port: str, user: str, home: str, env: dict) -> tuple[list[str], list[str]]:
    """The known-hosts lines ssh would read, and the files they come from (user's first)."""
    files: list[str] = []
    for key, default in (("userknownhostsfile", "~/.ssh/known_hosts ~/.ssh/known_hosts2"),
                         ("globalknownhostsfile", "/etc/ssh/ssh_known_hosts /etc/ssh/ssh_known_hosts2")):
        value = options.get(key, default)
        if value.lower() == "none":
            continue
        files += [expand(f, host, port, user, home) for f in shlex.split(value)]
    lines = []
    for f in files:
        try:
            lines += open(f, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            pass
    command = options.get("knownhostscommand", "")
    if command and command.lower() != "none":
        done = subprocess.run(["sh", "-c", expand(command, host, port, user, home)], capture_output=True, text=True,
                              env=env, timeout=60)
        lines += done.stdout.splitlines()
    return lines, files


def decide(host: str, port: str, options: dict, home: str, presented: str, user: str = "", env=None) -> tuple[bool, str]:
    """Whether ssh to host:port with these options (already merged with the config) takes the
    presented key ("type base64"); and why not."""
    env = dict(env if env is not None else os.environ)
    strict = options.get("stricthostkeychecking", "ask").lower()
    if strict in ("no", "off", "false"):
        return True, "StrictHostKeyChecking is off: any host key is taken"
    port = options.get("port", port) or "22"
    name = options.get("hostkeyalias") or options.get("hostname", host)
    name = expand(name, host, port, user, home)
    looked_up = name if port == "22" else f"[{name}]:{port}"
    lines, files = known_lines(options, host, port, user, home, env)
    key_type, blob = presented.split()[:2]
    named = False
    for line in lines:
        parts = line.strip().split()
        if not parts or parts[0].startswith("#"):
            continue
        if parts[0] == "@revoked" and len(parts) >= 4 and parts[3] == blob:
            return False, "the host key is revoked"
        if parts[0].startswith("@"):
            continue
        if len(parts) < 3 or not matches(looked_up, parts[0].split(",")):
            continue
        named = True
        if parts[1] == key_type and parts[2] == blob:
            return True, ""
    if named:
        return False, f"REMOTE HOST IDENTIFICATION HAS CHANGED for {looked_up}: Host key verification failed."
    if strict == "accept-new":
        if files:
            os.makedirs(os.path.dirname(files[0]) or ".", exist_ok=True)
            with open(files[0], "a") as fh:
                fh.write(f"{looked_up} {key_type} {blob}\n")
        return True, "accept-new took an unknown host key"
    return False, f"No {key_type} host key is known for {looked_up}: Host key verification failed."


def main(argv: list[str]) -> int:
    state = os.environ.get("FAKE_SSH_DIR", "")
    options, user, host, command = parse_argv(argv)
    home = os.environ.get("HOME", "")
    config = options.pop("-f", "") or os.path.join(home, ".ssh", "config")
    read_config(config, host, options, home)
    if not command and "-G" in argv:
        return 0

    def record(entry):
        if state:
            with open(os.path.join(state, "logins"), "a") as fh:
                fh.write(json.dumps({"t": time.time(), "user": options.get("user", user), "host": host,
                                     "command": " ".join(command), **entry}) + "\n")
    if state and os.path.exists(os.path.join(state, "down")):
        record({"refused": "connection refused"})
        print(f"ssh: connect to host {host} port {options.get('port', '22')}: Connection refused", file=sys.stderr)
        return 255
    presented = open(os.path.join(state, "presented")).read().strip() if state else ""
    ok, why = decide(host, options.get("port", "22"), options, home, presented, user)
    if not ok:
        record({"refused": why})
        print(why, file=sys.stderr)
        return 255
    record({"checked": not why})
    text = " ".join(command)
    if "cgroup.procs" in text:
        try:
            print(open(os.path.join(state, "probe")).read().strip())
        except OSError:
            print("0")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
