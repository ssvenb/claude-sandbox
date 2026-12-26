"""drivers/web/infra/processes.py: plugin servers' sockets."""
import os
import socket

import pytest
from infra import processes


@pytest.fixture
def pages(short_tmp):
    """A run's directory of its page servers, `.dir`, plugin `p` listening in it at `.socket`; `.elsewhere`, a directory that has what it has, where another listens."""
    class Pages:
        dir, elsewhere, heard = short_tmp / "pages", short_tmp / "elsewhere", {}
        socket = dir / "p/socket/socket"
    for top in (Pages.dir, Pages.elsewhere):
        (top / "p/socket").mkdir(parents=True)
        listening = Pages.heard[top] = socket.socket(socket.AF_UNIX)
        listening.bind(str(top / "p/socket/socket"))
        listening.listen()
        listening.setblocking(False)
    yield Pages
    for listening in Pages.heard.values():
        listening.close()


def reached(pages, top) -> bool:
    """Whether somebody connected to the one that listens below `top`."""
    try:
        pages.heard[top].accept()[0].close()
        return True
    except BlockingIOError:
        return False


def test_a_plugins_server_is_reached_on_its_socket_and_one_that_is_gone_is_not(pages):
    processes.connect(str(pages.socket)).close()
    assert reached(pages, pages.dir)
    pages.heard[pages.dir].close()
    with pytest.raises(ConnectionRefusedError):  # nothing listens there any more
        processes.connect(str(pages.socket))
    for gone in ("p/socket/none", "p/none/socket", "none/socket/socket"):
        with pytest.raises(FileNotFoundError):
            processes.connect(str(pages.dir / gone))


@pytest.mark.parametrize("at", ["p/socket/socket", "p/socket", "p"], ids=["the-socket", "its-directory", "the-plugins-directory"])
@pytest.mark.parametrize("absolute", [True, False], ids=["absolute", "relative"])
def test_SEC_120_a_link_the_runs_code_put_on_the_way_is_never_followed(pages, at, absolute):
    """This machine's docker.sock, say, is not reached as the web UI's user, whichever part of the path the run swapped."""
    link, target = pages.dir / at, pages.elsewhere / at
    link.rename(pages.dir.parent / "moved")
    link.symlink_to(target if absolute else os.path.relpath(target, link.parent))
    with pytest.raises(OSError):
        processes.connect(str(pages.socket))
    assert not reached(pages, pages.elsewhere)


def test_a_link_above_what_the_run_can_write_to_is_the_users_own(pages):
    """A HOME that is one, say."""
    (pages.dir.parent / "home").symlink_to(pages.dir.parent)
    processes.connect(str(pages.dir.parent / "home/pages/p/socket/socket")).close()
    assert reached(pages, pages.dir)


@pytest.mark.parametrize("make", [lambda p: p.write_text("x"), lambda p: p.mkdir(), os.mkfifo], ids=["file", "directory", "fifo"])
def test_SEC_120_what_is_no_socket_is_not_connected_to_and_leaves_no_descriptor(pages, make):
    pages.socket.unlink()
    make(pages.socket)
    before = len(os.listdir("/proc/self/fd"))
    for _ in range(3):
        with pytest.raises(OSError, match="not a socket"):  # at once: nobody writes into the FIFO
            processes.connect(str(pages.socket))
    assert len(os.listdir("/proc/self/fd")) == before
