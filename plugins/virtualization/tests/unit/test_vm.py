"""plugins/virtualization/host/vm.py, the program in the VM's container: what it takes of an image, what it starts QEMU with, and when it ends; with stand-ins for QEMU's tools (conftest.py). With the real ones: tests/real/acceptance/stack/test_stack_kvm.py and
test_stack_kvm_vm.py."""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time

import pytest
from support.harness import load
from support.poll import until

vm = load("plugins/virtualization/host/vm.py")
made = load("plugins/virtualization/tests/unit/conftest.py")
SECRET = "5" * 64
SPEC = {"image": "project", "sha256": None, "cpus": 3, "memoryGb": 2, "diskGb": 4, "imageGb": 1, "seed": {"meta-data": "m", "user-data": "u"}}


def connected(at, **said):
    s = socket.create_connection((at, vm.PORT), 5)
    s.settimeout(10)
    s.sendall(json.dumps(said).encode() + b"\n")
    return s


def held(its, **more):
    return connected(its.at, secret=SECRET, op="hold", **{"from": 0, "vm": SPEC, **more})


def sent(its, data: bytes, pieces=1, last=True, size=None, **more):
    s = connected(its.at, secret=SECRET, op="image", size=size)
    step = len(data) // pieces or 1
    for n in range(0, len(data), step):
        piece = data[n:n + step]
        s.sendall(len(piece).to_bytes(4, "big") + piece)
    if last:
        s.sendall(bytes(4))
    return s


# --- an image's header (SEC-154) --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("data, why", [
    (made.qcow2(), None), (made.qcow2(version=2), None), (b"", "no qcow2"), (b"QFI\xfb\0\0\0\3", "no qcow2"), (b"KDMV" + bytes(200), "no qcow2"), (made.qcow2(version=4), "version 2 or 3"),
    (made.qcow2(backing=104), "backing file"), (made.qcow2(version=2, backing=72), "backing file"), (made.qcow2(features=4), "external data file"), (made.qcow2(snapshots=65536), "a snapshot"), (made.qcow2(features=0b11011), None)],
    ids=["good", "version 2", "empty", "cut short", "vmdk", "version 4", "backing", "backing of version 2", "data file", "snapshots", "compressed"])
def test_SEC_154_the_header_is_read_before_any_of_qemus_code_does(tmp_path, data, why):
    (tmp_path / "i").write_bytes(data)
    if why is None:
        return vm.header(str(tmp_path / "i"))
    with pytest.raises(vm.Refused, match=why):
        vm.header(str(tmp_path / "i"))


@pytest.mark.parametrize("info, why", [
    ({"virtual-size": 4 << 30}, None), ({"virtual-size": (4 << 30) + 1}, "virtual size, 4.0 GiB, is over diskGb"), ({"virtual-size": 1, "backing-filename": "/etc/shadow"}, "backing file"),
    ({"virtual-size": 1, "format-specific": {"data": {"data-file": "x"}}}, "external data file"), ({"virtual-size": 1, "snapshots": [{}]}, "a snapshot")])
def test_SEC_154_qemu_img_has_the_second_look(tmp_path, monkeypatch, info, why):
    (tmp_path / "i").write_bytes(made.qcow2())
    (tmp_path / "qemu-img").write_text(f"#!/bin/sh\necho '{json.dumps(info)}'\necho \"$@\" >{tmp_path}/args; ulimit -v >>{tmp_path}/args; ulimit -t >>{tmp_path}/args\n")
    (tmp_path / "qemu-img").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    if why is None:
        vm.looked_at(str(tmp_path / "i"), 4)
    else:
        with pytest.raises(vm.Refused, match=why):
            vm.looked_at(str(tmp_path / "i"), 4)
    assert (tmp_path / "args").read_text().splitlines() == [f"info --output=json -f qcow2 {tmp_path}/i", str(2 << 20), "30"]  # 2 GiB, 30 s


@pytest.mark.parametrize("does, why", [("while :; do :; done", "CPU time"), ("echo no such >&2; exit 1", "cannot read it.*no such"), ("exec sleep 60", "more than 2 s")])
def test_SEC_154_a_look_that_takes_too_much_is_a_refusal(tmp_path, monkeypatch, does, why):
    monkeypatch.setattr(vm, "CPU_TIME", 1)
    monkeypatch.setattr(vm, "LOOK", 2 if "sleep" in does else 20)
    (tmp_path / "i").write_bytes(made.qcow2())
    (tmp_path / "qemu-img").write_text(f"#!/bin/sh\n{does}\n")
    (tmp_path / "qemu-img").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    with pytest.raises(vm.Refused, match=why):
        vm.looked_at(str(tmp_path / "i"), 4)


@pytest.mark.skipif(not shutil.which("qemu-img"), reason="no qemu-img here")
def test_SEC_154_real_images_by_the_real_qemu_img(tmp_path):
    def image(name, *args):
        subprocess.run(["qemu-img", *args], check=True, capture_output=True, cwd=tmp_path)
        return str(tmp_path / name)
    vm.looked_at(image("good", "create", "-f", "qcow2", "good", "1G"), 1)
    for name, args, why in (("large", ("create", "-f", "qcow2", "large", "2G"), "virtual size"), ("over", ("create", "-f", "qcow2", "-b", "good", "-F", "qcow2", "over"), "backing"),
                            ("data", ("create", "-f", "qcow2", "-o", "data_file=raw,data_file_raw=on", "data", "1M"), "data file")):
        with pytest.raises(vm.Refused, match=why):
            vm.looked_at(image(name, *args), 1)


def test_check_says_why_it_refuses_the_projects_image(tmp_path):
    (tmp_path / "i").write_bytes(b"no")
    for args, said in ((["check", str(tmp_path / "i"), "4"], "no qcow2"), (["what"], "vm.py serve")):
        done = subprocess.run([sys.executable, "-I", str(made.PROGRAM), *args], capture_output=True, text=True, timeout=20)
        assert done.returncode == 1 and said in done.stderr and "Traceback" not in done.stderr


# --- QEMU ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("vendor, cpu", [("GenuineIntel", "host,vmx=off"), ("AuthenticAMD", "host,svm=off"), ("HygonGenuine", "host,svm=off"), ("", "host,vmx=off")])
def test_SEC_157_the_hosts_cpu_without_its_virtualization(vendor, cpu):
    assert vm.without_kvm(f"processor\t: 0\nvendor_id\t: {vendor}\nflags\t: vmx svm\n") == cpu


def test_VIRT_34_VIRT_35_the_plugins_own_kernel_is_started_directly_and_any_other_has_a_graphics_device():
    own, other = (vm.arguments(SPEC, "10.0.0.2", "/base/i", "/vm/d", "/tmp/s", "c", kernel) for kernel in ("/own", None))
    assert own[own.index("-kernel") + 1] == "/own/vmlinuz" and own[own.index("-initrd") + 1] == "/own/initrd" and "VGA" not in own
    assert other[other.index("-device", other.index("virtio-rng-pci")) + 1] == "VGA" and "-kernel" not in other
    for args in (own, other):
        disk = json.loads(args[args.index("-blockdev") + 1])
        assert disk["driver"] == "qcow2" and disk["backing"] == {"driver": "qcow2", "read-only": True, "backing": None, "file": {"driver": "file", "read-only": True, "filename": "/base/i"}}
        assert "user,id=net,hostfwd=tcp:10.0.0.2:2222-:22" in args and args[args.index("-smp") + 1] == "3" and args[args.index("-m") + 1] == "2G" and "-nodefaults" in args


def test_SEC_155_qemu_has_its_bound_and_one_arena(machine):
    its = machine(SECRET)
    with held(its) as s:
        assert made.line(s) == {"started": True}
        assert until(lambda: len(machine.args()) and machine.args()[-1].isdigit())
        assert machine.args()[-2:] == ["MALLOC_ARENA_MAX=1", str(4 << 20)]  # 2 GiB and 2 more, in KiB
        assert machine.files() == ["disk.qcow2"]


def test_what_a_console_printed_is_shown_without_a_terminals_marks():
    assert vm.text(b"a\r\n\r\n\x1b[2J\x1b[1;31mred\x1b[0m\x07\nlast", 2) == "red\nlast" and vm.text(b"", 5) == ""


# --- its life ------------------------------------------------------------------------------------------------------------------------------

def test_VIRT_39_VIRT_40_a_qemu_that_ends_is_told_of_with_its_last_words_and_leaves_nothing(machine):
    machine.ends("for i in 1 2 3 4 5 6; do echo \"word $i\" >&2; done; exit 3")
    its = machine(SECRET)
    with held(its) as s:
        assert [made.line(s), made.line(s)] == [{"started": True}, {"ended": 3, "error": "word 2\nword 3\nword 4\nword 5\nword 6"}]
        assert until(lambda: not its.runs()) and machine.files() == []


def test_VIRT_28_down_ends_it_at_once(machine):
    its = machine(SECRET)
    with held(its) as s:
        assert made.line(s) == {"started": True}
        s.sendall(b'{"op": "down"}\n')
        assert until(lambda: not its.runs()) and machine.files() == [] and its.process.returncode == 0


def test_VIRT_38_without_a_word_of_the_broker_it_ends_and_with_one_it_goes_on(machine):
    its = machine(SECRET, silence=2)
    with held(its) as s:
        for _ in range(6):
            time.sleep(0.5)
            assert its.runs()
            s.sendall(b'{"op": "alive"}\n')
    assert its.runs()  # the connection alone is gone
    assert until(lambda: not its.runs(), 10) and machine.files() == [] and "nothing was heard" in its.process.stdout.read()


def test_a_broker_that_comes_back_is_told_what_it_missed(machine):
    its = machine(SECRET)
    with held(its) as s:
        assert made.line(s) == {"started": True}
    with connected(its.at, secret=SECRET, op="hold", **{"from": 0}) as s:
        assert made.line(s) == {"started": True}
    with connected(its.at, secret=SECRET, op="hold", **{"from": 1}) as s:
        def console():
            s.sendall(b'{"op": "console"}\n')
            return made.line(s)["console"].splitlines()
        assert until(lambda: console() == [f"console line {n}" for n in range(11, 31)])  # QEMU's stand-in may print them only now


def test_VIRT_28_it_ends_though_what_is_to_be_removed_goes_meanwhile(tmp_path):
    """Regression: as QEMU is killed both threads, the one that kills it and the one that waits for it, remove what is in the volume; the one that came too late ended nothing."""
    ends = ("import importlib.util, os, sys; spec = importlib.util.spec_from_file_location('vm', sys.argv[1]); vm = importlib.util.module_from_spec(spec); spec.loader.exec_module(vm)\n"
            "vm.os.listdir = lambda path: ['gone-by-now']\ntry:\n    vm.Program('s', '127.0.0.1', sys.argv[2]).end()\nexcept OSError as e:\n    sys.exit(f'it goes on: {e}')")
    done = subprocess.run([sys.executable, "-c", ends, str(made.PROGRAM), str(tmp_path)], capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("first", [b"\n", b"0" * 64 + b"\n", b'{"secret": "' + b"0" * 64 + b'", "op": "hold"}\n', b'{"op": "down"}\n', b"[]\n", b'{"secret": 5}\n', b"[" * 5000 + b"\n"])
def test_SEC_152_a_connection_without_the_secret_is_ended_and_does_nothing(machine, first):
    its = machine(SECRET)
    with held(its) as s, socket.create_connection((its.at, vm.PORT), 5) as other:
        assert made.line(s) == {"started": True}
        other.settimeout(15)
        other.sendall(first)
        try:
            assert other.recv(100) == b""
        except ConnectionResetError:
            pass
        assert its.runs()


def test_VIRT_40_what_a_killed_one_left_goes_first(machine):
    (machine.volume / "left").mkdir()
    (machine.volume / "left/more").touch()
    (machine.volume / "image.qcow2").write_bytes(b"x")
    machine(SECRET)
    assert until(lambda: machine.files() == [])


# --- an image of the agent's -------------------------------------------------------------------------------------------------------------------

def test_VIRT_21_an_image_is_received_whole_and_started_from(machine):
    its, data = machine(SECRET), made.qcow2(3_000_000)
    with held(its, vm={**SPEC, "image": "agent", "sha256": hashlib.sha256(data).hexdigest()}) as s, sent(its, data, 7, size=len(data)):
        assert [made.line(s), made.line(s)] == [{"received": hashlib.sha256(data).hexdigest()}, {"started": True}]
        assert (machine.volume / "image.qcow2").read_bytes() == data
        assert until(lambda: str(machine.volume / "image.qcow2") in machine.beside("args").read_text()) and "VGA" in machine.args()


@pytest.mark.parametrize("data, how, more, why", [
    (made.qcow2(), {}, {"sha256": "0" * 64}, "its SHA-256 is"), (made.qcow2(), {"last": False}, {}, "broke off after 200 bytes"), (made.qcow2(), {"size": 300}, {}, "200 bytes of 300"),
    (made.qcow2(), {"size": (1 << 30) + 1}, {}, "larger than imageGb"), (made.qcow2(backing=1), {}, {}, "backing file")], ids=["another sum", "cut off", "shorter than said", "too large", "backing"])
def test_SEC_153_VIRT_27_an_image_that_is_not_taken_is_removed_and_nothing_started(machine, data, how, more, why):
    its = machine(SECRET)
    with held(its, vm={**SPEC, "image": "agent", **more}) as s:
        sent(its, data, **how).close()
        said = made.line(s)
        if "received" in said:
            said = made.line(s)
        assert why in said["refused"] and until(lambda: not its.runs()) and machine.files() == [] and not machine.beside("args").exists()


def test_VIRT_27_an_image_that_stalls_is_given_up(machine):
    its = machine(SECRET)  # which waits 1.5 s, not 60
    with held(its, vm={**SPEC, "image": "agent"}) as s, sent(its, made.qcow2(), last=False):
        assert "no byte for" in made.line(s)["refused"] and until(lambda: not its.runs()) and machine.files() == []


def test_SEC_153_the_bytes_are_counted_whatever_was_said(tmp_path, monkeypatch):
    monkeypatch.setattr(vm, "GIB", 1000)
    monkeypatch.setattr(vm, "SPARE", 0)
    a, b = socket.socketpair()
    with a, b:
        a.sendall((1001).to_bytes(4, "big") + bytes(1001))
        with pytest.raises(vm.Refused, match="larger than imageGb"):
            vm.received(b, str(tmp_path / "i"), None, 1, None)
    a, b = socket.socketpair()
    with a, b, pytest.raises(vm.Refused, match="no space left"):
        monkeypatch.setattr(vm, "SPARE", 1 << 60)
        vm.received(b, str(tmp_path / "i"), 5, 1, None)
