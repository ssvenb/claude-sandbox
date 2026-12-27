"""drivers/web/domain/demos.py: the live sessions' demos, their links, and the port of its own each has off loopback."""
import asyncio
import errno
import os
import socket
from types import SimpleNamespace as NS

import pytest
from domain import demos, state

DEMO = {"run_id": "0a1b2c", "demo": True, "port": 5173, "container": "sandbox-demo-0a1b2c", "title": "Its demo"}


@pytest.fixture(autouse=True)
def nothing_kept(monkeypatch):
    monkeypatch.setattr(state, "sessions", {})
    monkeypatch.setattr(state, "described", {})
    monkeypatch.setattr(demos, "own", None)


def session(run_id="0a1b2c", project="p", exit=None):
    s = NS(run_id=run_id, project=project, exit=exit)
    state.sessions[f"{run_id}-{len(state.sessions)}"] = s
    return s


def test_a_demo_is_live_while_a_session_of_its_run_runs():
    """WEB-249, WEB-330: its item alone, left behind by a session that ended, makes none; nor does another item with a port."""
    state.described["p"] = {"live": [DEMO, {**DEMO, "port": 1, "demo": False}, {**DEMO, "port": 2, "container": None}, {**DEMO, "port": None},
                                     {**DEMO, "run_id": "ffffff"}]}
    assert demos.live() == {}
    session(exit=0)
    session("", project="")
    assert demos.live() == {}
    s = session()
    assert demos.live() == {("0a1b2c", 5173): ("sandbox-demo-0a1b2c.", 5173)}, "WEB-249: asked for without the dot at its end"
    s.exit = 0
    assert demos.live() == {}


def test_a_demos_link_is_its_name_or_the_port_of_its_own_or_why_it_has_none(monkeypatch):
    """WEB-332, WEB-331: what the page fills in is where it was opened."""
    assert demos.linked(DEMO) == {**DEMO, "url": "//0a1b2c-5173.{hostport}/"}
    monkeypatch.setattr(demos, "own", {("0a1b2c", 5173): 40001})
    assert demos.linked(DEMO) == {**DEMO, "url": "http://{host}:40001/"}
    demos.own[("0a1b2c", 5173)] = "no port to be had"
    assert demos.linked(DEMO) == {**DEMO, "url": "", "unavailable": "no port to be had"}
    demos.own.clear()
    assert demos.linked(DEMO)["unavailable"] == "its port is not open yet"
    other = {"run_id": "0a1b2c", "url": "https://console", "title": "VM"}
    assert demos.linked(other) == other


async def echo(reader, writer):
    """A demo: says each line again, and ends with the connection."""
    async for line in reader:
        writer.write(b"demo: " + line)
    writer.close()


def ports(monkeypatch, body):
    """Runs body(look, live): `live` which demos there are, to change; `look()` a look of the server's at them, `look.servers` what listens for each then."""
    with socket.socket() as one, socket.socket() as two:  # the test's own two, which no other test beside it has
        one.bind(("127.0.0.1", 0)), two.bind(("127.0.0.1", 0))
        monkeypatch.setattr(demos, "PORTS", [one.getsockname()[1], two.getsockname()[1]])

    async def go():
        servers, there = {}, {}

        def look():
            return demos._look(look.listen, servers)
        look.servers, look.listen = servers, lambda port: socket.create_server(("127.0.0.1", port))
        monkeypatch.setattr(demos, "live", lambda: dict(there))
        monkeypatch.setattr(demos, "own", {})
        try:
            await asyncio.wait_for(body(look, there), 60)
        finally:
            for server in servers.values():
                server.close()
    asyncio.run(go())


def test_each_live_demo_has_a_port_every_connection_to_which_is_passed_on_for_as_long_as_it_is_live(monkeypatch):
    """WEB-331."""
    async def body(look, live):
        served = await asyncio.start_server(echo, "127.0.0.1", 0)
        one, two = ("0a1b2c", 5173), ("ffffff", 3000)
        live[one] = live[two] = served.sockets[0].getsockname()
        await look()
        at = dict(demos.own)
        assert at.keys() == {one, two} and len(set(at.values())) == 2
        await look()
        assert demos.own == at  # its port stays its own
        reader, writer = await asyncio.open_connection("127.0.0.1", at[one])
        writer.write(b"hello\n")
        assert await reader.readline() == b"demo: hello\n"
        writer.write(b"bye\n")
        writer.write_eof()  # its half closed: the demo's answer still comes
        assert await reader.read() == b"demo: bye\n"
        writer.close()
        its = look.servers[one]
        assert its.is_serving()
        del live[one]
        await look()
        assert demos.own == {two: at[two]}
        assert not its.is_serving() and its.sockets == ()
        try:  # and nothing goes to the demo any more; whether anybody answers there says nothing, since the port may be another program's by now
            reader, writer = await asyncio.open_connection("127.0.0.1", at[one])
            writer.write(b"hello\n")
            assert await asyncio.wait_for(reader.readline(), 1) != b"demo: hello\n"
        except (OSError, TimeoutError):
            pass
        else:
            writer.close()
        served.close()
    ports(monkeypatch, body)


def test_a_connection_to_a_demo_that_does_not_listen_or_is_over_is_closed(monkeypatch):
    async def body(look, live):
        demo = ("0a1b2c", 5173)
        with socket.create_server(("127.0.0.1", 0)) as s:
            live[demo] = s.getsockname()
        await look()  # nothing listens at its address
        for _ in range(2):
            reader, writer = await asyncio.open_connection("127.0.0.1", demos.own[demo])
            assert await reader.read() == b""
            writer.close()
            live.clear()  # and over, before the next look
    ports(monkeypatch, body)


def test_a_connection_the_browser_breaks_off_ends_the_demos_too(monkeypatch):
    async def body(look, live):
        ended = asyncio.Event()

        async def waits(reader, writer):
            writer.write(b"hello")
            try:
                await reader.read()
            except OSError:
                pass
            writer.close()
            ended.set()
        served = await asyncio.start_server(waits, "127.0.0.1", 0)
        live[("0a1b2c", 5173)] = served.sockets[0].getsockname()
        await look()
        reader, writer = await asyncio.open_connection("127.0.0.1", demos.own[("0a1b2c", 5173)])
        assert await reader.readexactly(5) == b"hello"
        writer.transport.abort()
        await ended.wait()
        served.close()
    ports(monkeypatch, body)


def test_WEB_331_where_every_port_is_taken_why_is_kept_and_said_once_and_it_is_tried_again(monkeypatch, capsys):
    async def body(look, live):
        demo, listen = ("0a1b2c", 5173), look.listen
        live[demo] = ("127.0.0.1", 1)

        def none(port):
            raise OSError(errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))
        look.listen = none
        await look()
        await look()
        assert demos.own[demo] == f"no port could be opened for it: each of the ports {demos.PORTS[0]} to {demos.PORTS[-1]} is taken"
        assert capsys.readouterr().err.count("run 0a1b2c: no port could be opened for its demo") == 1
        look.listen = listen
        await look()
        assert demos.own[demo] == demos.PORTS[0]
        live.clear()
        await look()
        assert demos.own == {}
    ports(monkeypatch, body)


def test_WEB_331_one_that_is_taken_is_passed_over(monkeypatch):
    async def body(look, live):
        with socket.create_server(("127.0.0.1", demos.PORTS[0])):
            live[("0a1b2c", 5173)] = live[("ffffff", 1)] = ("127.0.0.1", 1)
            await look()
            [refused] = [why for why in demos.own.values() if why != demos.PORTS[1]]
            assert len(demos.own) == 2 and "is taken" in refused
    ports(monkeypatch, body)


def test_WEB_331_the_ports_are_those_the_stack_publishes():
    assert (demos.PORTS[0], demos.PORTS[-1], len(demos.PORTS)) == (17840, 17871, 32)


def test_a_server_that_keeps_ports_looks_on(monkeypatch):
    """keep_ports(): own from the start, a look every EVERY seconds until its loop ends."""
    looks = []

    async def look(address, servers):
        looks.append((address, demos.own))
        if len(looks) == 3:
            raise KeyboardInterrupt
    monkeypatch.setattr(demos, "EVERY", 0)
    monkeypatch.setattr(demos, "_look", look)
    with pytest.raises(KeyboardInterrupt):
        demos.keep_ports("192.0.2.1")
    assert looks == [("192.0.2.1", {})] * 3
