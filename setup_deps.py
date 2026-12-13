#!/usr/bin/env python3
"""Install what the test suites need on the host (Arch Linux or Ubuntu/Debian):

  QEMU + KVM access   tests/run_wayland_vm.py (VM + UI tests)
  OpenSSH, git        guest provisioning and the build checkout
  python3             all scripts and test drivers
  eet                 tests/test_sit.py (pacman: efl; elsewhere the one
                      ./build_enlightenment.py installs in /opt/enlightenment)

Build dependencies for EFL/Enlightenment/Terminology are installed by
./build_enlightenment.py itself.

  ./setup_deps.py          install missing packages, add you to the kvm group
  ./setup_deps.py --check  only report what is missing (no sudo); exit 1 if any
"""
import argparse
import grp
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS = ("qemu-system-x86_64", "qemu-img", "ssh", "scp", "ssh-keygen", "git", "python3")
PACMAN = ["qemu-base", "openssh", "git", "python", "python-pytest", "efl"]
APT = ["qemu-system-x86", "qemu-utils", "openssh-client", "git", "python3", "python3-pytest"]


def missing_tools(prefix: Path):
    missing = [t for t in TOOLS if not shutil.which(t)]
    if not shutil.which("eet") and not os.access(prefix / "bin/eet", os.X_OK):
        missing.append("eet")
    if importlib.util.find_spec("pytest") is None:
        missing.append("pytest")
    return missing


def kvm_ok(dev="/dev/kvm"):
    return os.access(dev, os.R_OK | os.W_OK)


def report(prefix: Path) -> int:
    missing = missing_tools(prefix)
    print(f"missing: {' '.join(missing)}" if missing else "all test tools present")
    print("/dev/kvm: accessible" if kvm_ok() else
          "/dev/kvm: not accessible (VM tests need it, or QEMU_ACCEL=tcg)")
    return 0 if not missing and kvm_ok() else 1


def sudo(*cmd):
    subprocess.run(["sudo", *cmd], check=True)


def install(prefix: Path) -> int:
    missing = missing_tools(prefix)
    if missing:
        print(f"Installing: {' '.join(missing)}")
        if shutil.which("pacman"):
            sudo("pacman", "-S", "--needed", "--noconfirm", *PACMAN)
        elif shutil.which("apt-get"):
            apt = ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-o", "DPkg::Lock::Timeout=600"]
            sudo(*apt, "update")
            sudo(*apt, "install", "-y", *APT)
        else:
            print(f"Unsupported package manager (expected pacman or apt-get); install: {' '.join(missing)}",
                  file=sys.stderr)
            return 1
    if not kvm_ok():
        user = os.environ.get("USER") or subprocess.run(["id", "-un"], stdout=subprocess.PIPE, text=True).stdout.strip()
        if not os.path.exists("/dev/kvm"):
            print("warning: /dev/kvm does not exist; enable virtualization in firmware or use QEMU_ACCEL=tcg",
                  file=sys.stderr)
        else:
            try:
                kvm = grp.getgrnam("kvm")
            except KeyError:
                kvm = None
            if kvm and kvm.gr_gid not in os.getgroups():
                sudo("usermod", "-aG", "kvm", user)
                print(f"Added {user} to the kvm group; log in again (or run 'newgrp kvm') for it to apply.")
    return report(prefix)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="setup_deps.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", action="store_true", help="only report what is missing (no sudo)")
    args = p.parse_args(argv)
    prefix = Path(os.environ.get("SYSTEM_PREFIX", "/opt/enlightenment"))
    return report(prefix) if args.check else install(prefix)


if __name__ == "__main__":
    sys.exit(main())
