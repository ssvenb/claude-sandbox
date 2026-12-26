"""The live sessions' demos (dev-server's): where each is reached, which front.py relays its name to (WEB-330), the port
of its own it has while this server listens off loopback without a login (WEB-331), and its link (WEB-332).
"""
import asyncio
import functools
import socket

from domain import plugins, state
from interfaces.driver.host import get_logger

log = get_logger("web UI server")

EVERY = 1  # seconds between looks at which demos are live, for their ports
own = None  # {(run id, port): the port of its own, or why it has none}; None: this server opens none


def live():
    """{(run id, port): (address, port)}: each demo of a session that runs, and where its container is reached (DEV-59)."""
    return {(s.run_id, i["port"]): (i["address"], i["port"])
            for s in list(state.sessions.values()) if s.project and s.exit is None
            for i in plugins.live_items(s.project, s.run_id)
            if i.get("demo") and isinstance(i.get("address"), str) and isinstance(i.get("port"), int)}


def linked(item):
    """A live item, a demo's with its link as far as this server knows it: the page, which knows where it was opened,
    fills in `{host}` and `{hostport}`, and links its name under localhost where it was opened there (items.ts)."""
    if not item.get("demo"):
        return item
    if own is None:
        return {**item, "url": f"//{item.get('run_id')}-{item.get('port')}.{{hostport}}/"}
    at = own.get((item.get("run_id"), item.get("port")), "its port is not open yet")
    return {**item, "url": f"http://{{host}}:{at}/"} if isinstance(at, int) else {**item, "url": "", "unavailable": at}


def keep_ports(address):
    """While the server runs on `address`, off loopback: a free port of it for each live demo, for as long as it is live."""
    global own
    own = {}
    asyncio.run(_keep(address))


async def _keep(address):
    servers = {}
    while True:
        await _look(address, servers)
        await asyncio.sleep(EVERY)


async def _look(address, servers):
    now = live()
    for demo in own.keys() - now.keys():
        del own[demo]
        if demo in servers:
            servers.pop(demo).close()
    for demo in now.keys() - servers.keys():
        try:
            sock = socket.create_server((address, 0), family=socket.AF_INET6 if ":" in address else socket.AF_INET)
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
