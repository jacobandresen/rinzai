"""Unit tests for the generic uitest library (no VM needed): python3 -m pytest tests/test_uitest.py"""
import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from uitest import keymaps, wait_for, WaitTimeout  # noqa: E402
from uitest.guest import Guest, GuestError  # noqa: E402
from uitest.qmp import QMP  # noqa: E402
from uitest.screen import Screen, diff, distinct, read_ppm  # noqa: E402
from uitest import security  # noqa: E402

pytest_plugins = ["pytester"]


def ppm(path, w, h, rgb):
    path.write_bytes(b"P6\n# c\n%d %d\n255\n" % (w, h) + bytes(rgb) * (w * h))
    return path


def test_keymaps_cover_printable_ascii_us():
    for c in (chr(i) for i in range(32, 127)):
        assert c in keymaps.US, c


def test_keymap_dk_letters_and_danish():
    assert keymaps.DK["æ"] == ("semicolon", False)
    assert keymaps.DK["Å"] == ("bracket_left", True)
    assert keymaps.DK[":"] == ("dot", True)
    with pytest.raises(ValueError):
        keymaps.get("xx")


def test_wait_for_returns_value_and_times_out():
    calls = iter([0, 0, 7])
    assert wait_for(lambda: next(calls), 5, sleep=lambda s: None) == 7
    t = [0.0]
    with pytest.raises(WaitTimeout, match="the thing"):
        wait_for(lambda: False, 2, "the thing", clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    assert issubclass(WaitTimeout, AssertionError)


def test_ppm_diff_distinct(tmp_path):
    a = ppm(tmp_path / "a.ppm", 4, 3, (0, 0, 0))
    b = ppm(tmp_path / "b.ppm", 4, 3, (255, 255, 255))
    c = ppm(tmp_path / "c.ppm", 4, 3, (10, 10, 10))
    assert read_ppm(a)[:2] == (4, 3)
    assert diff(a, b) == 1.0 and diff(a, a) == 0.0
    assert diff(a, c) == 0.0 and diff(a, c, tolerance=5) == 1.0
    assert diff(a, ppm(tmp_path / "d.ppm", 2, 2, (0, 0, 0))) == 1.0
    assert distinct(a) == 1
    (tmp_path / "bad.ppm").write_bytes(b"P3\n1 1\n255\n0 0 0")
    with pytest.raises(ValueError):
        read_ppm(tmp_path / "bad.ppm")


class FakeQMPServer:
    """Speaks just enough QMP: greeting, capabilities, records commands, screendump writes a PPM."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        self.commands = []
        self.colour = [0, 0, 0]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn, conn.makefile("rw", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps({"QMP": {}}) + "\n")
                f.flush()
                for line in f:
                    msg = json.loads(line)
                    self.commands.append(msg)
                    if msg["execute"] == "screendump":
                        ppm(Path(msg["arguments"]["filename"]), 2, 2, self.colour)
                    f.write(json.dumps({"return": {}}) + "\n")
                    f.flush()


@pytest.fixture
def server():
    s = FakeQMPServer()
    yield s
    s.sock.close()


def keys(server):
    return [(e["data"]["key"]["data"], e["data"]["down"]) for m in server.commands if m["execute"] == "input-send-event"
            for e in m["arguments"]["events"] if e["type"] == "key"]


def test_qmp_types_by_keymap(server):
    with QMP(f"tcp:127.0.0.1:{server.port}", keymap="dk") as q:
        q.type("æ:")
    assert keys(server) == [("semicolon", True), ("semicolon", False),
                            ("shift", True), ("dot", True), ("dot", False), ("shift", False)]
    with QMP(f"127.0.0.1:{server.port}") as q, pytest.raises(ValueError):
        q.type("æ")  # not on the default us keymap


def test_screen_wait_change(server, tmp_path):
    scr = Screen(lambda: QMP(f"tcp:127.0.0.1:{server.port}"), tmp_path / "art")
    scr.shot("base")
    with pytest.raises(WaitTimeout):
        scr.wait_change(0.6, "base", "same", 0.5)
    server.colour = [200, 0, 0]
    assert scr.wait_change(2, "base", "changed", 0.5) == 1.0
    server.colour = [0, 0, 0]
    assert scr.wait_restore(2, "base", "back", 0.1) == 0.0


def test_wait_pointer_ready(server, tmp_path):
    scr = Screen(lambda: QMP(f"tcp:127.0.0.1:{server.port}"), tmp_path)
    with pytest.raises(WaitTimeout):
        scr.wait_pointer_ready(timeout=0.5)  # fake screen never changes

    moves = []

    def colour_follows_pointer():
        while True:
            for m in server.commands[len(moves):]:
                moves.append(m)
                for e in m.get("arguments", {}).get("events", []):
                    if e["type"] == "abs" and e["data"]["axis"] == "x":
                        server.colour = [e["data"]["value"] % 256, 0, 0]
            time.sleep(0.01)
    threading.Thread(target=colour_follows_pointer, daemon=True).start()
    assert scr.wait_pointer_ready(timeout=5)


def test_guest_argv_and_errors(tmp_path):
    fake = tmp_path / "ssh"
    fake.write_text("#!/bin/sh\nfor last; do :; done\nsh -c \"$last\"\n")
    fake.chmod(0o755)
    g = Guest(port=2222, user="u", key="/k", ssh=str(fake))
    argv = g.argv("true")
    assert argv[0] == str(fake) and "u@127.0.0.1" in argv and argv[-1] == "true"
    assert ["-p", "2222"] == argv[argv.index("-p"):argv.index("-p") + 2]
    assert g.ok("true") and not g.ok("false")
    assert g.out("echo " + Guest.quote("a b")) == "a b"
    with pytest.raises(GuestError):
        g.out("exit 3")


def test_plugin_skips_without_options_and_saves_failure_shot(pytester, server, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent))
    for env in ("UITEST_QMP", "UITEST_SSH_PORT", "UITEST_ARTIFACTS"):
        monkeypatch.delenv(env, raising=False)
    pytester.makepyfile(test_x="""
        def test_needs_guest(guest):
            pass

        def test_fails_with_screen(screen):
            assert False
    """)
    r = pytester.runpytest("-p", "uitest.pytest_plugin")
    r.assert_outcomes(skipped=2)
    r = pytester.runpytest("-p", "uitest.pytest_plugin", f"--qmp=tcp:127.0.0.1:{server.port}", "--artifacts=art")
    r.assert_outcomes(skipped=1, failed=1)
    assert list((pytester.path / "art").glob("*failure.ppm"))


SS = """tcp   LISTEN 0 128   0.0.0.0:22   0.0.0.0:*   users:(("sshd",pid=1,fd=3))
tcp   LISTEN 0 4096  127.0.0.53%lo:53   0.0.0.0:*
udp   UNCONN 0 0     [::1]:323   [::]:*
tcp   LISTEN 0 128   [::]:8080   [::]:*
"""


def test_security_parse_and_exposed():
    socks = security.parse_ss(SS)
    assert socks[0] == {"proto": "tcp", "addr": "0.0.0.0", "port": 22, "process": "sshd"}
    assert [s["port"] for s in security.exposed(socks)] == [22, 8080]
    assert security.unexpected(["/a/b", "/c"], [r"/a/.*"]) == ["/c"]


def test_security_find_probes_on_local_tree(tmp_path):
    fake = tmp_path / "ssh"
    fake.write_text("#!/bin/sh\nfor last; do :; done\nsh -c \"$last\"\n")
    fake.chmod(0o755)
    root = tmp_path / "root"
    (root / "d").mkdir(parents=True)
    (root / "suid").write_text("")
    (root / "suid").chmod(0o4755)
    (root / "ww").write_text("")
    (root / "ww").chmod(0o666)
    (root / "d").chmod(0o777)
    (root / "plain").write_text("")
    g = Guest(ssh=str(fake))
    assert security.setuid_files(g, [root]) == [str(root / "suid")]
    assert security.world_writable(g, [root]) == [str(root / "d"), str(root / "ww")]


def test_vm_qemu_cmd_is_generic(tmp_path):
    from uitest import vm
    cmd = vm.build_qemu_cmd(disk=tmp_path / "d.qcow2", seed=tmp_path / "s.img", screen="800x600", vm_cpus=2,
                            vm_memory=1024, ssh_port=2200, serial_log=tmp_path / "serial", qmp_endpoint="tcp::4400",
                            pid_file=tmp_path / "pid", host_platform="linux", name="guest-x")
    assert cmd[cmd.index("-name") + 1] == "guest-x"
    assert "bochs-display,xres=800,yres=600,xmax=800,ymax=600" in cmd
    assert "tcp:127.0.0.1:4400,server=on,wait=off" in cmd
    lock = vm.FileLock(tmp_path / ".lock")
    assert lock.acquire() and not vm.FileLock(tmp_path / ".lock").acquire()
    lock.release()
    assert vm.sha256_file(ppm(tmp_path / "x.ppm", 1, 1, (0, 0, 0)))
