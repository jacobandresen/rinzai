#!/usr/bin/env python3
"""Check that a cursor image disappears from its old position."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qmp import read_ppm


def check_cursor_cleared(before_path, after_path, x, y, radius, minimum):
    before = read_ppm(before_path)
    after = read_ppm(after_path)
    if before[:2] != after[:2]:
        raise ValueError("screenshots have different dimensions")
    width, height, before_data = before
    _, _, after_data = after
    changed = total = 0
    for row in range(max(0, y - radius), min(height, y + radius + 1)):
        for column in range(max(0, x - radius), min(width, x + radius + 1)):
            offset = (row * width + column) * 3
            total += 1
            changed += before_data[offset:offset + 3] != after_data[offset:offset + 3]
    if total == 0:
        raise ValueError(f"cursor region ({x},{y},r={radius}) is outside {width}x{height} image")
    fraction = changed / total
    return fraction, fraction >= minimum


def main(argv):
    if len(argv) != 7:
        raise SystemExit("usage: cursor-test.py BEFORE AFTER X Y RADIUS MIN_CHANGED")
    try:
        fraction, ok = check_cursor_cleared(
            argv[1], argv[2], int(argv[3]), int(argv[4]), int(argv[5]), float(argv[6])
        )
    except ValueError as exc:
        raise SystemExit(str(exc))
    print(f"old cursor region changed: {fraction:.4f}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
