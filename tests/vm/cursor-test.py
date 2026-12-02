#!/usr/bin/env python3
"""Check that a cursor image disappears from its old position."""
import sys


def read_ppm(path):
    with open(path, "rb") as stream:
        magic = stream.readline().strip()
        if magic != b"P6":
            raise SystemExit(f"{path}: expected binary PPM")
        dimensions = stream.readline().split()
        width, height = map(int, dimensions)
        max_value = int(stream.readline())
        if max_value != 255:
            raise SystemExit(f"{path}: unsupported PPM range")
        data = stream.read()
    return width, height, data


def main(argv):
    if len(argv) != 7:
        raise SystemExit("usage: cursor-test.py BEFORE AFTER X Y RADIUS MIN_CHANGED")
    before = read_ppm(argv[1])
    after = read_ppm(argv[2])
    if before[:2] != after[:2]:
        raise SystemExit("screenshots have different dimensions")
    width, height, before_data = before
    _, _, after_data = after
    x, y, radius = map(int, argv[3:6])
    minimum = float(argv[6])
    changed = total = 0
    for row in range(max(0, y - radius), min(height, y + radius + 1)):
        for column in range(max(0, x - radius), min(width, x + radius + 1)):
            offset = (row * width + column) * 3
            total += 1
            changed += before_data[offset:offset + 3] != after_data[offset:offset + 3]
    fraction = changed / total
    print(f"old cursor region changed: {fraction:.4f}")
    return 0 if fraction >= minimum else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
