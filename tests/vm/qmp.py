#!/usr/bin/env python3
"""Minimal cross-platform QMP client used by the VM UI tests.

Drives the guest through QEMU's virtual keyboard/tablet so the tests do not
depend on any in-guest automation tool, and captures screenshots.

Supports both Unix domain sockets (Linux/macOS) and TCP endpoints such as
``tcp:127.0.0.1:4444`` or ``127.0.0.1:4444`` (Windows and cross-platform).

Usage:
  qmp.py ENDPOINT screendump FILE.ppm
  qmp.py ENDPOINT type TEXT          # typed as physical keys on a Danish (dk) layout
  qmp.py ENDPOINT keys COMBO...      # e.g. ret esc ctrl-alt-x shift-dot
  qmp.py ENDPOINT click XF YF BUTTON # XF/YF are 0..1 screen fractions; BUTTON left|right|middle
  qmp.py ENDPOINT move XF YF
  qmp.py - diff A.ppm B.ppm          # prints fraction of differing pixels
  qmp.py - distinct A.ppm            # prints number of distinct colours (blank screen ~ 1)
  qmp.py - png A.ppm B.png           # converts when Pillow is available
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from uitest import qmp as _qmp  # noqa: E402
from uitest.keymaps import DK  # noqa: E402,F401
from uitest.qmp import ALIASES, KEY_DELAY, parse_endpoint  # noqa: E402,F401
from uitest.screen import diff, distinct, read_ppm, to_png  # noqa: E402,F401


class QMP(_qmp.QMP):
    """The rinzai guest types on a Danish layout."""

    def __init__(self, endpoint, timeout=30, keymap="dk"):
        super().__init__(endpoint, timeout=timeout, keymap=keymap)


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    sock, op, args = argv[1], argv[2], argv[3:]
    if op == "diff":
        print(f"{diff(args[0], args[1]):.6f}")
        return
    if op == "distinct":
        print(distinct(args[0]))
        return
    if op == "png":
        to_png(args[0], args[1])
        return
    with QMP(sock) as q:
        if op == "screendump":
            q.cmd("screendump", filename=str(args[0]))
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
