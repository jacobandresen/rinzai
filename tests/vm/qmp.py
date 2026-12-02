#!/usr/bin/env python3
"""Minimal QMP client used by the VM UI tests.

Drives the guest through QEMU's virtual keyboard/tablet so the tests do not
depend on any in-guest automation tool, and captures screenshots.

Usage:
  qmp.py SOCKET screendump FILE.ppm
  qmp.py SOCKET type TEXT          # typed as physical keys on a Danish (dk) layout
  qmp.py SOCKET keys COMBO...      # e.g. ret esc ctrl-alt-x shift-dot
  qmp.py SOCKET click XF YF BUTTON # XF/YF are 0..1 screen fractions; BUTTON left|right|middle
  qmp.py SOCKET move XF YF
  qmp.py - diff A.ppm B.ppm        # prints fraction of differing pixels
  qmp.py - distinct A.ppm          # prints number of distinct colours (blank screen ~ 1)
  qmp.py - png A.ppm B.png         # converts when Pillow is available
"""
import json
import socket
import sys
import time

KEY_DELAY = 0.03

# Physical key (QEMU qcode) + shift state producing each character on the
# Danish pc105 layout. Letters/digits share US positions.
DK = {" ": ("spc", False), "\n": ("ret", False), "\t": ("tab", False),
      ".": ("dot", False), ":": ("dot", True), ",": ("comma", False),
      ";": ("comma", True), "-": ("slash", False), "_": ("slash", True),
      "/": ("7", True), "!": ("1", True), '"': ("2", True), "#": ("3", True),
      "%": ("5", True), "&": ("6", True), "(": ("8", True), ")": ("9", True),
      "=": ("0", True), "+": ("minus", False), "?": ("minus", True),
      "æ": ("semicolon", False), "Æ": ("semicolon", True),
      "ø": ("apostrophe", False), "Ø": ("apostrophe", True),
      "å": ("bracket_left", False), "Å": ("bracket_left", True)}
for c in "abcdefghijklmnopqrstuvwxyz":
    DK[c] = (c, False)
    DK[c.upper()] = (c, True)
for c in "0123456789":
    DK[c] = (c, False)

ALIASES = {"enter": "ret", "escape": "esc", "space": "spc", "control": "ctrl"}


class QMP:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(30)
        self.sock.connect(path)
        self.file = self.sock.makefile("rw")
        self._read()  # greeting
        self.cmd("qmp_capabilities")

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
            if ch not in DK:
                raise SystemExit(f"unsupported character for dk typing: {ch!r}")
            qcode, shift = DK[ch]
            self.combo(f"shift-{qcode}" if shift else qcode)

    def move(self, xf, yf):
        self.events([{"type": "abs", "data": {"axis": "x", "value": int(float(xf) * 32767)}},
                     {"type": "abs", "data": {"axis": "y", "value": int(float(yf) * 32767)}}])

    def click(self, xf, yf, button):
        self.move(xf, yf)
        time.sleep(0.3)
        for down in (True, False):
            self.events([{"type": "btn", "data": {"down": down, "button": button}}])
            time.sleep(0.1)


def read_ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    tokens, pos = [], 0
    while len(tokens) < 4:
        while data[pos:pos + 1].isspace():
            pos += 1
        if data[pos:pos + 1] == b"#":
            pos = data.index(b"\n", pos)
            continue
        end = pos
        while not data[end:end + 1].isspace():
            end += 1
        tokens.append(data[pos:end])
        pos = end
    if tokens[0] != b"P6":
        raise SystemExit(f"{path}: not a binary PPM")
    w, h = int(tokens[1]), int(tokens[2])
    return w, h, data[pos + 1:pos + 1 + w * h * 3]


def diff(a, b):
    wa, ha, pa = read_ppm(a)
    wb, hb, pb = read_ppm(b)
    if (wa, ha) != (wb, hb):
        return 1.0
    changed = 0
    for i in range(0, len(pa), 3):
        if (abs(pa[i] - pb[i]) > 16 or abs(pa[i + 1] - pb[i + 1]) > 16
                or abs(pa[i + 2] - pb[i + 2]) > 16):
            changed += 1
    return changed / (wa * ha)


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    sock, op, args = argv[1], argv[2], argv[3:]
    if op == "diff":
        print(f"{diff(args[0], args[1]):.6f}")
        return
    if op == "distinct":
        _, _, px = read_ppm(args[0])
        print(len({px[i:i + 3] for i in range(0, len(px), 3 * 7)}))
        return
    if op == "png":
        try:
            from PIL import Image
        except ImportError:
            return
        Image.open(args[0]).save(args[1])
        return
    q = QMP(sock)
    if op == "screendump":
        q.cmd("screendump", filename=args[0])
    elif op == "type":
        q.type(args[0])
    elif op == "keys":
        for spec in args:
            q.combo(spec)
    elif op == "click":
        q.click(args[0], args[1], args[2])
    elif op == "move":
        q.move(args[0], args[1])
    elif op == "powerdown":
        q.cmd("system_powerdown")
    elif op == "quit":
        q.cmd("quit")
    else:
        raise SystemExit(f"unknown operation: {op}")


if __name__ == "__main__":
    main(sys.argv)
