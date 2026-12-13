"""Screenshots (binary PPM from QMP screendump), pixel diffs and waiting on the screen."""
import time
from pathlib import Path

from .wait import WaitTimeout

def read_ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    tokens, pos, n = [], 0, len(data)
    while len(tokens) < 4:
        while pos < n and data[pos:pos + 1].isspace():
            pos += 1
        if pos >= n:
            raise ValueError(f"{path}: truncated PPM header")
        if data[pos:pos + 1] == b"#":
            nl = data.find(b"\n", pos)
            pos = n if nl == -1 else nl + 1
            continue
        end = pos
        while end < n and not data[end:end + 1].isspace():
            end += 1
        tokens.append(data[pos:end])
        pos = end
    if tokens[0] != b"P6":
        raise ValueError(f"{path}: not a binary PPM")
    w, h, maxval = int(tokens[1]), int(tokens[2]), int(tokens[3])
    if w <= 0 or h <= 0 or maxval != 255:
        raise ValueError(f"{path}: unsupported PPM geometry/maxval ({w}x{h}, {maxval})")
    expected = w * h * 3
    pixels = data[pos + 1:pos + 1 + expected]
    if len(pixels) < expected:
        raise ValueError(f"{path}: truncated PPM pixel data ({len(pixels)} < {expected})")
    return w, h, pixels


def diff(a, b, tolerance=16):
    """Fraction of pixels whose channels differ by more than tolerance (1.0 for different sizes)."""
    wa, ha, pa = read_ppm(a)
    wb, hb, pb = read_ppm(b)
    if (wa, ha) != (wb, hb):
        return 1.0
    changed = 0
    for i in range(0, len(pa), 3):
        if (abs(pa[i] - pb[i]) > tolerance or abs(pa[i + 1] - pb[i + 1]) > tolerance
                or abs(pa[i + 2] - pb[i + 2]) > tolerance):
            changed += 1
    return changed / (wa * ha)


def distinct(path):
    _, _, px = read_ppm(path)
    return len({px[i:i + 3] for i in range(0, len(px), 3 * 7)})


def to_png(src, dst):
    try:
        from PIL import Image
    except ImportError:
        return False
    Image.open(src).save(dst)
    return True


class Screen:
    """Named screenshots in an artifacts directory, taken through a QMP connection factory."""

    def __init__(self, connect, artifacts):
        self.connect = connect  # () -> QMP context manager
        self.artifacts = Path(artifacts)
        self.artifacts.mkdir(parents=True, exist_ok=True)

    def path(self, name):
        return self.artifacts / f"{name}.ppm"

    def shot(self, name):
        with self.connect() as q:
            q.screendump(self.path(name))
        return self.path(name)

    def diff(self, a, b):
        return diff(self.path(a), self.path(b))

    def _wait(self, timeout, base, name, ok, what, interval=0.5):
        deadline = time.monotonic() + timeout
        while True:
            self.shot(name)
            d = self.diff(base, name)
            if ok(d):
                return d
            if time.monotonic() >= deadline:
                raise WaitTimeout(f"screen {what} (diff {d:.6f}) within {timeout}s: {base} -> {name}")
            time.sleep(interval)

    def wait_pointer_ready(self, timeout=30, min_frac=0.0001):
        """Wait until absolute pointer motion shows on screen (the guest has bound the
        virtual tablet). Moves between two points until a screenshot differs."""
        deadline = time.monotonic() + timeout
        a, b = (0.30, 0.30), (0.70, 0.30)
        while True:
            with self.connect() as q:
                q.move(*a)
            time.sleep(0.3)
            self.shot("pointer-a")
            with self.connect() as q:
                q.move(*b)
            time.sleep(0.3)
            self.shot("pointer-b")
            if self.diff("pointer-a", "pointer-b") > min_frac:
                return True
            if time.monotonic() >= deadline:
                raise WaitTimeout(f"pointer motion not visible within {timeout}s (virtual tablet not ready?)")

    def wait_change(self, timeout, base, name, min_frac):
        return self._wait(timeout, base, name, lambda d: d > min_frac, f"did not change more than {min_frac}")

    def wait_restore(self, timeout, base, name, max_frac):
        return self._wait(timeout, base, name, lambda d: d < max_frac, f"did not return within {max_frac}")
