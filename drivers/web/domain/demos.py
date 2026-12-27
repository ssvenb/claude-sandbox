"""The live sessions' demos (dev-server's): where each is reached, which front.py relays its name to (WEB-330), the port
of its own it has while this server listens off loopback without a login (WEB-331), and its link (WEB-332).
"""
import asyncio
import contextlib
import functools

from domain import plugins, state
from interfaces.driver.host import get_logger

log = get_logger("web UI server")

PORTS = range(17840, 17872)  # those the stack publishes (WEB-331)
EVERY = 1  # seconds between looks at which demos are live, for their ports
own = None  # {(run id, port): the port of its own, or why it has none}; None: this server opens none


def where(item):
    """(host, port) at which a live item's container is asked: by its name on the network it shares with this one, with a dot at its end, so that no name of the host's search
    domains is tried in its place (WEB-249, DEV-59); None for one that has none."""
    name, port = item.get("container"), item.get("port")
    return (f"{name}.", port) if isinstance(name, str) and name and isinstance(port, int) else None


def live():
    """{(run id, port): (host, port)}: each demo of a session that runs, and where its container is reached."""
    return {(s.run_id, i["port"]): where(i)
            for s in list(state.sessions.values()) if s.project and s.exit is None
            for i in plugins.live_items(s.project, s.run_id)
            if i.get("demo") and where(i)}


def linked(item):
    """A live item, a demo's with its link as far as this server knows it: the page, which knows where it was opened,
    fills in `{host}` and `{hostport}`, and links its name under localhost where it was opened there (items.ts)."""
    if not item.get("demo"):
        return item
    if own is None:
        return {**item, "url": f"//{item.get('run_id')}-{item.get('port')}.{{hostport}}/"}
    at = own.get((item.get("run_id"), item.get("port")), "its port is not open yet")
    return {**item, "url": f"http://{{host}}:{at}/"} if isinstance(at, int) else {**item, "url": "", "unavailable": at}


def keep_ports(listen):
    """While the server runs off loopback: a free one of PORTS for each live demo, for as long as it is live. `listen(port)`: a socket that listens there, or OSError."""
    global own
    own = {}
    asyncio.run(_keep(listen))


async def _keep(listen):
    servers = {}
    while True:
        await _look(listen, servers)
        await asyncio.sleep(EVERY)


def _free(listen, used):
    for port in PORTS:
        if port not in used:
            with contextlib.suppress(OSError):
                return listen(port)
    raise OSError(f"each of the ports {PORTS[0]} to {PORTS[-1]} is taken")


async def _look(listen, servers):
    now = live()
    for demo in own.keys() - now.keys():
        del own[demo]
        if demo in servers:
            servers.pop(demo).close()
    for demo in now.keys() - servers.keys():
        try:
            sock = _free(listen, {port for port in own.values() if isinstance(port, int)})
            servers[demo] = await asyncio.start_server(functools.partial(_relay, demo), sock=sock)
            own[demo] = sock.getsockname()[1]
        except OSError as e:
            if demo not in own:  # tried again at each look, said once
                log.warning(f"run {demo[0]}: no port could be opened for its demo: {e}; its link is shown as unavailable until one is")
            own[demo] = f"no port could be opened for it: {e}"


async def _relay(demo, reader, writer):
    """A connection to a demo's own port, passed on to the demo as it is, both ways."""
    try:
        async with asyncio.timeout(10):
            up_reader, up_writer = await asyncio.open_connection(*live()[demo])
    except (KeyError, OSError):  # over by now, or not listening yet (TimeoutError is an OSError)
        return writer.close()
    try:
        await asyncio.gather(_pass(reader, up_writer), _pass(up_reader, writer))
    except OSError:
        pass  # one of them hung up: so do both
    finally:
        writer.close()
        up_writer.close()


async def _pass(source, to):
    while data := await source.read(1 << 16):
        to.write(data)
        await to.drain()
    to.write_eof()
