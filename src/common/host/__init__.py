"""What every layer shares on YOUR machine and that is no layer's own: where the checkout is, and how
the sandbox's host code writes (REQUIREMENTS.md › Logging). It uses nothing else of the sandbox, so
anything may use it.

Two channels:

  user output    for whoever watches what they started (a run's or install.sh's terminal):
                 say (a line), step (a stage begins), ok (a stage done), warn (`⚠️  COMPONENT: MESSAGE`
                 on stderr, LOG-02) and Die, a refusal (`❌ COMPONENT: MESSAGE`, exit status 1,
                 LOG-03), said by refuse() where the process ends.
  diagnostics    for whoever looks into a problem later: get_logger(COMPONENT) (LOG-08), its lines on
                 stderr, `<N>COMPONENT: MESSAGE` on the journal's stream (LOG-09), else
                 `TIMESTAMP LEVEL COMPONENT: MESSAGE` (LOG-10); debug only with CLAUDE_SANDBOX_LOG=debug
                 (LOG-12). stamped() gives a log file's lines in that format (LOG-15).

And what keeps secrets out of them (SECURITY.md › Logging): bare_url() (SEC-87), failed_command()
(LOG-24, SEC-90); on_loopback(), whether a URL leads to this machine's own loopback; Repeated, a repeated operation's failures said once per reason (LOG-34..LOG-36).
"""
from __future__ import annotations

import ipaddress
import logging
import os
import re
import socket
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

SANDBOX = Path(__file__).resolve().parents[3]  # the sandbox checkout: run.sh, plugins/, agents/, drivers/
DEBUG_ENV = "CLAUDE_SANDBOX_LOG"  # LOG-12: `debug` turns debug lines on, any other value leaves them off


# --- user output (LOG-01..LOG-03) -----------------------------------------------------------------

class Die(Exception):
    """A refusal: said by refuse() as `❌ COMPONENT: MESSAGE`, exit status 1 (LOG-03). `component`
    names who refuses where that is not the process's own (a plugin, an agent)."""

    def __init__(self, message: str = "", component: str | None = None):
        super().__init__(message)
        self.component = component


def say(*lines, file=None):
    """A line for whoever watches the run. Flushed at once: what bash and docker print comes in
    between, and a chat session's stdout is a pipe."""
    print(*lines, file=file or sys.stdout, flush=True)


def step(text: str, file=None) -> None:
    """A stage begins (`▸ TEXT`, after an empty line)."""
    say(f"\n▸ {text}", file=file)


def ok(text: str, file=None) -> None:
    """A stage, or a thing checked, done (`  ✓ TEXT`)."""
    say(f"  ✓ {text}", file=file)


def warning(component: str, message: str) -> str:
    """The line a warning is said with (LOG-02)."""
    return f"⚠️  {component}: {message}"


def warn(component: str, message: str) -> None:
    """LOG-02: `⚠️  COMPONENT: MESSAGE` on standard error, and the caller goes on."""
    print(warning(component, message), file=sys.stderr, flush=True)


# A refusal that names who refuses first, as the sandbox's stage helpers and interfaces do ("Plugin
# 'netbird': …", "Agent 'claude' …"): its component is that plugin or agent (LOG-03), however many
# processes its text crossed on its way (a stage job's answer, a session's).
OWNER = re.compile(r"(?:Plugin|Agent) '([^'\n]+)'(: )?")


def refusal(e: Die, component: str) -> str:
    """The line a refusal is said with: `❌ COMPONENT: MESSAGE`, COMPONENT its own where it has one,
    else the plugin or agent its message names first, else `component` (the process's)."""
    message, own = str(e), e.component
    m = OWNER.match(message) if own is None else None
    if m:
        own, message = m.group(1), message[m.end():] if m.group(2) else message
    return f"❌ {own or component}: {message}"


def refuse(e: Die, component: str) -> int:
    """LOG-03: the refusal `e` said on standard error; the exit status it ends its process with (1)."""
    print(refusal(e, component), file=sys.stderr, flush=True)
    return 1


# --- diagnostics (LOG-08..LOG-12) ----------------------------------------------------------------

PRIORITY = {logging.ERROR: 3, logging.WARNING: 4, logging.INFO: 6, logging.DEBUG: 7}  # LOG-09: syslog's
NAMES = {logging.ERROR: "ERROR", logging.WARNING: "WARNING", logging.INFO: "INFO", logging.DEBUG: "DEBUG"}


def debug_on(environ=None) -> bool:
    """LOG-12: debug lines only where CLAUDE_SANDBOX_LOG is `debug`, exactly."""
    return (os.environ if environ is None else environ).get(DEBUG_ENV) == "debug"


def on_journal(fd: int = 2, environ=None) -> bool:
    """LOG-09: whether `fd` is the journal's stream (JOURNAL_STREAM names its device and inode)."""
    named = (os.environ if environ is None else environ).get("JOURNAL_STREAM", "")
    dev, _, ino = named.partition(":")
    try:
        st = os.fstat(fd)
        return bool(named) and (int(dev), int(ino)) == (st.st_dev, st.st_ino)
    except (OSError, ValueError):
        return False


def now_stamp(when: float | None = None) -> str:
    """LOG-10: the local time in ISO 8601, to the second, with its UTC offset."""
    return datetime.fromtimestamp(time.time() if when is None else when).astimezone().isoformat(timespec="seconds")


def stamped(level: str, component: str, message: str, when: float | None = None) -> str:
    """LOG-10, LOG-11: `message` as diagnostic lines in a log file's format, each line of it with the
    prefix, the text ending in a newline. `level`: error, warning, info or debug."""
    prefix = f"{now_stamp(when)} {level.upper()} {component}: "
    return "".join(f"{prefix}{line}\n" for line in str(message).split("\n"))


class _Format(logging.Formatter):
    """LOG-09 on the journal's stream, else LOG-10; each line of a message with the prefix (LOG-11)."""

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if record.exc_info:  # a stack trace is a diagnostic's, at debug (LOG-06)
            message += "\n" + self.formatException(record.exc_info)
        level = min(PRIORITY, key=lambda n: abs(n - record.levelno))
        if on_journal():
            prefix = f"<{PRIORITY[level]}>{record.component}: "
        else:
            prefix = f"{now_stamp(record.created)} {NAMES[level]} {record.component}: "
        return "\n".join(prefix + line for line in message.split("\n"))


_QUIET = []  # set by as_job(): this process is a job, its standard error its answer's


def as_job() -> None:
    """LOG-16: this process is a job of the service interface (SVC-41): it writes no diagnostic line
    at info or debug, so that its standard error stays the reason its call failed (SVC-46)."""
    _QUIET[:] = [True]


class _Stderr(logging.Handler):
    """Writes to the standard error of the moment (a test's or a re-executed daemon's), at the level
    CLAUDE_SANDBOX_LOG asks for when the line is written (LOG-12); a job's at warning and above."""

    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno < logging.INFO and not debug_on() or record.levelno < logging.WARNING and _QUIET:
            return
        try:
            sys.stderr.write(self.format(record) + "\n")
            sys.stderr.flush()
        except Exception:  # noqa: BLE001 - writing the diagnostics itself failed: nothing to say it with (LOG-33)
            pass


class Logger(logging.LoggerAdapter):
    """A component's diagnostics logger: error, warning, info and debug (LOG-08)."""

    def __init__(self, component: str):
        base = logging.getLogger(f"claude-sandbox.{component}")
        base.setLevel(logging.DEBUG)
        base.propagate = False
        if not base.handlers:
            handler = _Stderr()
            handler.setFormatter(_Format())
            base.addHandler(handler)
        super().__init__(base, {"component": component})
        self.component = component

    def process(self, msg, kwargs):
        kwargs.setdefault("extra", {})["component"] = self.component
        return msg, kwargs

    def debug_on(self) -> bool:
        return debug_on()


def get_logger(component: str) -> Logger:
    """LOG-08: the diagnostics logger of `component` (lower case, as the user knows it)."""
    return Logger(component)


# --- what never to log (SECURITY.md › Logging) ---------------------------------------------------

def bare_url(url: str) -> str:
    """SEC-87: `url` without its query string, its fragment and any user name or password in it."""
    try:
        parts = urlsplit(str(url))
        netloc = parts.netloc.rpartition("@")[2]
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    except ValueError:
        return str(url).split("?", 1)[0].split("#", 1)[0]


def on_loopback(url: str) -> bool:
    """Whether the host of `url` is this machine's loopback (CPX-10, USR-14, USR-15): `localhost`, a name under it, or an address of 127.0.0.0/8 or ::1, in whichever
    form a resolver takes one."""
    try:
        host = (urlsplit(url).hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host.partition("%")[0])
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.inet_aton(host))  # 127.1, 0x7f000001
        except (OSError, ValueError, UnicodeError):
            return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def masked(text: str, secrets=()) -> str:
    """SEC-90: `text` with each secret value of `secrets` replaced with `***`."""
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


def failed_command(argv, status, stderr: str = "", secrets=(), lines: int = 5) -> str:
    """LOG-24, SEC-90: a failed command as a diagnostic says it: its line, its exit status and the
    last `lines` lines of its standard error, each secret handed to it `***`."""
    said = [line for line in str(stderr or "").splitlines() if line.strip()][-lines:]
    head = f"{' '.join(str(a) for a in argv)} failed (exit {status})"
    return masked("\n".join([head + (":" if said else ""), *said]), secrets)


# --- repeated operations (LOG-34..LOG-37) --------------------------------------------------------

class Repeated:
    """A repeated operation's diagnostics: a failure warned once per reason (LOG-34, LOG-35), at
    debug while it fails the same way, and one info line when it succeeds again, saying how long it
    failed (LOG-36). `what` names the operation and what it concerns."""

    def __init__(self, log: Logger, what: str):
        self.log, self.what = log, what
        self.since: float | None = None  # its first failed attempt's time, while it fails
        self.reason: str | None = None

    def failed(self, reason: str, next_: str = "", now: float | None = None) -> None:
        now = time.time() if now is None else now
        line = f"{self.what} failed: {reason}" + (f"; {next_}" if next_ else "")
        if self.since is None:
            self.since = now
        if reason == self.reason:
            self.log.debug(line)
        else:
            self.log.warning(line)
        self.reason = reason

    def succeeded(self, said: str = "", now: float | None = None) -> bool:
        """Whether it had failed: then its recovery is logged (with `said`, what it did)."""
        if self.since is None:
            return False
        now = time.time() if now is None else now
        took = max(0, round(now - self.since))
        self.log.info(f"{self.what} succeeded after failing for {took} s" + (f": {said}" if said else ""))
        self.since = self.reason = None
        return True
