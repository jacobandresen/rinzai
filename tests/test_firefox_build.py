#!/usr/bin/env python3
"""Host checks of rinzai's Firefox package (build/firefox/dist/firefox-*.tar.xz):
every ELF file is position independent, fully RELRO with immediate binding,
has a non-executable stack, and the main libraries use stack protectors.
  python3 -m pytest tests/test_firefox_build.py
"""
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PKGS = sorted((ROOT / "build" / "firefox" / "dist").glob("firefox-*.tar.xz"))

pytestmark = pytest.mark.skipif(not PKGS or not shutil.which("readelf"),
                                reason="no Firefox package (./build_firefox.py build) or no readelf")


@pytest.fixture(scope="module")
def unpacked(tmp_path_factory):
    d = tmp_path_factory.mktemp("ff")
    with tarfile.open(PKGS[-1]) as tar:
        tar.extractall(d, filter="data")
    return d / "firefox"


def elf_files(root):
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink() and p.open("rb").read(4) == b"\x7fELF":
            yield p


def readelf(*args):
    return subprocess.run(["readelf", *args], capture_output=True, text=True, env={"LC_ALL": "C"}).stdout


def test_package_has_no_removed_components(unpacked):
    names = {p.name for p in unpacked.iterdir()}
    for gone in ("crashreporter", "updater", "pingsender", "minidump-analyzer", "update-settings.ini"):
        assert gone not in names, f"{gone} is in the package"


def test_every_elf_is_hardened(unpacked):
    problems = []
    for f in elf_files(unpacked):
        rel = f.relative_to(unpacked)
        header = readelf("-h", str(f))
        if "DYN (" not in header:
            problems.append(f"{rel}: not position independent")
        segs = readelf("-lW", str(f))
        if "GNU_RELRO" not in segs:
            problems.append(f"{rel}: no RELRO")
        stack = re.search(r"GNU_STACK.*", segs)
        if not stack or "RWE" in stack.group(0):
            problems.append(f"{rel}: executable or missing GNU_STACK")
        dyn = readelf("-d", str(f))
        if "BIND_NOW" not in dyn and not re.search(r"FLAGS_1.*\bNOW\b", dyn):
            problems.append(f"{rel}: lazy binding (partial RELRO)")
        if "TEXTREL" in dyn:
            problems.append(f"{rel}: text relocations")
        if re.search(r"\((RPATH|RUNPATH)\).*\[(?!\$ORIGIN)", dyn):
            problems.append(f"{rel}: absolute RPATH/RUNPATH")
    assert not problems, "\n".join(problems)


def test_main_binaries_use_stack_protector(unpacked):
    for name in ("libxul.so", "firefox", "libmozsandbox.so"):
        syms = readelf("--dyn-syms", "-W", str(unpacked / name))
        assert "__stack_chk_fail" in syms, f"{name} is built without stack protector"


def test_no_x11_in_wayland_only_build(unpacked):
    needed = readelf("-d", str(unpacked / "libxul.so"))
    assert not re.search(r"NEEDED.*\[(libX11|libxcb|libXext|libXrandr)", needed), needed
