"""drivers/web/infra/processes.py: plugin servers' sockets."""
import socket

import pytest
from infra import processes


def test_a_plugins_server_is_reached_on_its_socket_never_through_a_planted_link(tmp_path):
    real = socket.socket(socket.AF_UNIX)
    real.bind(str(tmp_path / "real"))
    real.listen()
    processes.connect(str(tmp_path / "real")).close()
    (tmp_path / "planted").symlink_to(tmp_path / "real")  # this machine's docker.sock, say
    with pytest.raises(OSError):
        processes.connect(str(tmp_path / "planted"))
    (tmp_path / "file").write_text("")
    with pytest.raises(OSError, match="not a socket"):
        processes.connect(str(tmp_path / "file"))
    real.close()
    with pytest.raises(ConnectionRefusedError):  # nothing listens there any more
        processes.connect(str(tmp_path / "real"))
    with pytest.raises(FileNotFoundError):
        processes.connect(str(tmp_path / "none"))
