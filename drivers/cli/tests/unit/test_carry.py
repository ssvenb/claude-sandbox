"""drivers/cli/carry.py: what is a FILE to export into or to import, with the program that asks the Docker broker stood in for (CFG-30 to CFG-32, SEC-137, SEC-138). As the user meets it: acceptance/test_export_import.py."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("cli_carry", Path(__file__).resolve().parents[2] / "carry.py")
carry = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(carry)


@pytest.fixture
def folder(tmp_path):
    (own := tmp_path / "own").mkdir(mode=0o700)
    return own


class Asked:
    """`.said`: what the broker's answer is; `.had` each operation with what was handed over."""

    def __init__(self, said=b"{}"):
        self.said, self.had = said, []

    def __call__(self, op, text):
        self.had.append((op, text))
        if isinstance(self.said, Exception):
            raise self.said
        return self.said


def why(argv, asked=None) -> str:
    asked = asked or Asked()
    with pytest.raises(carry.Die) as e:
        carry.run([str(a) for a in argv], asked)
    return str(e.value)


def test_CFG_31_SEC_137_what_the_broker_gives_is_in_a_new_file_of_the_users_alone(folder, capsys):
    asked = Asked(b'{"a": "of-a-secret"}')
    before = os.umask(0)
    try:
        assert carry.run(["--export", str(folder / "x.json")], asked) == 0
    finally:
        os.umask(before)
    assert (folder / "x.json").read_bytes() == asked.said and (folder / "x.json").stat().st_mode & 0o777 == 0o600 and asked.had == [("export", b"")]
    assert os.listdir(folder) == ["x.json"] and "of-a-secret" not in (said := capsys.readouterr().out) and "secrets" in said and "LLM" in said


def test_SEC_137_one_that_was_made_meanwhile_is_left_as_it_is(folder):
    def asked(op, text):
        (folder / "x.json").write_text("another's")
        return b"{}"
    assert "cannot be made: File exists" in why(["--export", folder / "x.json"], asked) and (folder / "x.json").read_text() == "another's" and os.listdir(folder) == ["x.json"]


def test_SEC_137_a_disk_that_is_full_leaves_no_part_of_it(folder, monkeypatch):
    def full(fd):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(carry.os, "fsync", full)
    assert "cannot be written: No space" in why(["--export", folder / "x.json"], Asked(b"{}")) and os.listdir(folder) == []


@pytest.mark.parametrize("wrong", ["-", "there", "link", "sub", "sub/", "none/x", "open/x", "..", ""])
def test_SEC_137_what_is_no_new_file_in_a_directory_of_the_users_alone_is_refused_before_anybody_is_asked(folder, wrong):
    (folder / "there").touch(), (folder / "link").symlink_to("nowhere"), (folder / "sub").mkdir(), (folder / "open").mkdir()
    (folder / "open").chmod(0o770)
    file, asked = wrong if wrong in ("-", "") else f"{folder}/{wrong}", Asked()
    assert file in why(["--export", file], asked) and asked.had == []


def test_SEC_137_another_users_directory_is_refused(folder, monkeypatch):
    monkeypatch.setattr(carry.os, "getuid", lambda: os.stat(folder).st_uid + 1)
    assert "is not yours" in why(["--export", folder / "x"])


def test_CFG_30_what_the_file_holds_is_handed_over_and_a_line_printed_for_each_thing(folder, capsys):
    (file := folder / "x.json").touch(0o600)
    file.write_text('{"projects": {"é \\ud800": {}}}')
    asked = Asked(b'["project a b", "roles"]')
    assert carry.run(["--import", str(file)], asked) == 0 and capsys.readouterr().out == "✓ project a b\n✓ roles\n"
    [(op, text)] = asked.had
    assert op == "import" and json.loads(text) == json.loads(file.read_text())


@pytest.mark.parametrize("held, mode, says", [("{}", 0o640, "is open to others (mode 0640)"), ("[]", 0o600, "not one JSON object"), ("", 0o600, "not one JSON object"), ("{}{}", 0o600, "not one JSON object"),
                                              ("[" * 100_000, 0o600, "not one JSON object"), ("\udcff", 0o600, "not one JSON object"), (None, 0o600, "is no regular file"), ("none", None, "No such file")])
def test_CFG_32_a_file_that_is_none_to_import_is_named_and_nobody_asked(folder, held, mode, says):
    file, asked = folder / "x.json", Asked()
    if held is None:
        os.mkfifo(file, mode)
    elif mode:
        file.write_text(held, errors="surrogateescape")
        file.chmod(mode)
    said = why(["--import", file], asked)
    assert str(file) in said and says in said and asked.had == []


def test_CFG_32_as_much_as_16_mib_is_taken_and_no_byte_more(folder, monkeypatch):
    monkeypatch.setattr(carry, "MOST", 3 << 20)
    (file := folder / "x.json").touch(0o600)
    file.write_text("{}" + " " * (carry.MOST - 2))
    assert carry.run(["--import", str(file)], Asked(b"[]")) == 0
    file.write_text("{}" + " " * (carry.MOST - 1))
    assert "more than the 3 MiB" in why(["--import", file])


@pytest.mark.parametrize("argv", [["--export"], ["--import"], ["--export", "a", "b"], ["--import", "a", "--chat"], ["--export", "--import"]])
def test_CFG_33_one_file_and_nothing_beside_it(argv):
    asked = Asked()
    assert argv[0] in why(argv, asked) and asked.had == []
