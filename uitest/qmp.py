"""QEMU Machine Protocol client: keyboard, tablet, screendump.

Endpoints: a Unix socket path, or tcp:HOST:PORT / HOST:PORT (Windows).
"""
import json
import socket
import time

from . import keymaps

KEY_DELAY = 0.03

ALIASES = {"enter": "ret", "escape": "esc", "space": "spc", "control": "ctrl"}


def parse_endpoint(endpoint):
    """Parse a QMP endpoint into ('tcp', (host, port)) or ('unix', path)."""
    text = str(endpoint)
    if text.startswith("tcp:"):
        host_port = text[4:]
        host, port_s = host_port.rsplit(":", 1)
        return ("tcp", (host or "127.0.0.1", int(port_s)))
    if ":" in text and not (len(text) >= 2 and text[1] == ":" and ("\\" in text or "/" in text)):
        host, port_s = text.rsplit(":", 1)
        if port_s.isdigit():
            return ("tcp", (host or "127.0.0.1", int(port_s)))
    return ("unix", text)


class QMP:
    def __init__(self, endpoint, timeout=30, keymap="us"):
        self.keymap = keymaps.get(keymap) if isinstance(keymap, str) else dict(keymap)
        kind, addr = parse_endpoint(endpoint)
        if kind == "tcp":
            self.sock = socket.create_connection(addr, timeout=timeout)
            self.sock.settimeout(timeout)
        else:
            if not hasattr(socket, "AF_UNIX"):
                raise RuntimeError(f"Unix sockets are not supported on this platform; use tcp:HOST:PORT instead of {endpoint!r}")
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(timeout)
            self.sock.connect(addr)
        self.file = self.sock.makefile("rw", encoding="utf-8", newline="\n")
        self._read()  # greeting
        self.cmd("qmp_capabilities")

    def close(self):
        try:
            self.file.close()
        finally:
            self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def _read(self):
        line = self.file.readline()
        if not line:
            raise RuntimeError("QMP connection closed")
        return json.loads(line)

    def cmd(self, name, **args):
        msg = {"execute": name}
        if args:
            msg["arguments"] = args
        self.file.write(json.dumps(msg) + "\n")
        self.file.flush()
        while True:
            reply = self._read()
            if "error" in reply:
                raise RuntimeError(f"QMP {name} failed: {reply['error']}")
            if "return" in reply:
                return reply["return"]

    def events(self, events):
        self.cmd("input-send-event", events=events)

    def key(self, qcode, down):
        self.events([{"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": qcode}}}])

    def combo(self, spec):
        parts = [ALIASES.get(p, p) for p in spec.split("-")]
        for p in parts:
            self.key(p, True)
            time.sleep(KEY_DELAY)
        for p in reversed(parts):
            self.key(p, False)
            time.sleep(KEY_DELAY)

    def type(self, text):
        for ch in text:
            if ch not in self.keymap:
                raise ValueError(f"character {ch!r} is not in the keymap")
            qcode, shift = self.keymap[ch]
            self.combo(f"shift-{qcode}" if shift else qcode)

    def move(self, xf, yf):
        x = max(0, min(32767, int(float(xf) * 32767)))
        y = max(0, min(32767, int(float(yf) * 32767)))
        self.events([
            {"type": "abs", "data": {"axis": "x", "value": x}},
            {"type": "abs", "data": {"axis": "y", "value": y}},
        ])

    def click(self, xf, yf, button):
        self.move(xf, yf)
        time.sleep(0.3)
        for down in (True, False):
            self.events([{"type": "btn", "data": {"down": down, "button": button}}])
            time.sleep(0.1)

    def screendump(self, path):
        self.cmd("screendump", filename=str(path))
        return path
