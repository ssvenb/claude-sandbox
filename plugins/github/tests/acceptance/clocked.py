"""A Python script run with its clock offset: `python -I clocked.py OFFSET_FILE SCRIPT ARG...`. The file holds the
seconds its clock is ahead of the machine's, read at each look at the clock, so a test moves a job worker's clock
(hub.py's Worker) while it runs. Both of Python's clocks move, the wall's (`time.time`, `datetime.now`) and the
monotonic one, as they do for a process whose machine lets that time pass: a test holds the code to neither.
A script of this folder's, not libfaketime, which CI installs for token-auth's tests alone."""
import datetime
import runpy
import sys
import time

file = sys.argv[1]
_time, _time_ns, _mono, _mono_ns = time.time, time.time_ns, time.monotonic, time.monotonic_ns
_gmtime, _localtime, _strftime, _ctime = time.gmtime, time.localtime, time.strftime, time.ctime


def ahead() -> float:
    with open(file) as f:
        return float(f.read() or 0)


time.time = lambda: _time() + ahead()
time.time_ns = lambda: _time_ns() + int(ahead() * 1e9)
time.monotonic = lambda: _mono() + ahead()
time.monotonic_ns = lambda: _mono_ns() + int(ahead() * 1e9)
time.gmtime = lambda s=None: _gmtime(time.time() if s is None else s)
time.localtime = lambda s=None: _localtime(time.time() if s is None else s)
time.ctime = lambda s=None: _ctime(time.time() if s is None else s)
time.strftime = lambda form, t=None: _strftime(form, time.localtime() if t is None else t)
_datetime = datetime.datetime


class Kind(type):
    def __instancecheck__(cls, x):
        return isinstance(x, _datetime)


class Clocked(_datetime, metaclass=Kind):
    @classmethod
    def now(cls, tz=None):
        return _datetime.fromtimestamp(time.time(), tz)

    @classmethod
    def utcnow(cls):
        return _datetime.fromtimestamp(time.time(), datetime.timezone.utc).replace(tzinfo=None)


datetime.datetime = Clocked
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
